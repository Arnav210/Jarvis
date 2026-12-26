"""Jarvis's read-only capture archive and paged object-monitoring history."""
from collections import deque
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
import ast
from io import BytesIO
import json
import math
import os
import re
import subprocess
import sys
import zipfile
from urllib.request import urlopen
import time as clock_time
from pathlib import Path
from pydantic import BaseModel, StrictInt

import hmac
import sys
from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw
from face_privacy import FacePrivacy, PrivacyUnavailable

FACE_BLUR_ENABLED = False  # Paused at the user's request.
IMAGE_PRIVACY_VERSION = "faces-v1" if FACE_BLUR_ENABLED else "unblurred-v1"
FACE_PRIVACY = FacePrivacy()
PRIVACY_HEADERS = {"Cache-Control": "private, no-store", "X-Privacy-Mode": IMAGE_PRIVACY_VERSION, "X-Content-Type-Options": "nosniff"}


class DepthGapRequest(BaseModel):
    detection_ids: list[StrictInt]

app = FastAPI()
# Preserve the existing dashboard access configuration.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])
# Learner sign-in and onboarding gate every route in this file (default deny).
# See docs/ONBOARDING.md for configuration and the room-info service token.
import onboarding
onboarding.install(app)
BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
JARVIS_DIR = BASE_DIR.parent
if str(JARVIS_DIR / "src") not in sys.path:
    sys.path.insert(0, str(JARVIS_DIR / "src"))

from jarvis.vision.object_rules import (
    configured_prompts as configured_rule_prompts,
    evaluate_rules as evaluate_object_rules,
    load_config as load_object_rules,
)
from jarvis.rfid import tag_store

OBJECT_RULES_CONFIG = JARVIS_DIR / "config" / "object-rules.json"
RUNS_DIR = JARVIS_DIR / "Masks" / "runs"
MONITOR_DIR = JARVIS_DIR / "object_monitor" / "object_monitor"
SAM3_SOURCE = JARVIS_DIR / "src" / "jarvis" / "vision" / "sam3_process.py"
EVENT_TYPES = {"new_object", "object_missing", "object_returned", "person_count_changed"}
# Keep image access allowlisted; optional face processing is currently paused.
def privacy_response(result):
    data, count = result
    return Response(data, media_type="image/png",
                    headers={**PRIVACY_HEADERS, "X-Privacy-Mode": "faces-v1" if FACE_BLUR_ENABLED else "unblurred-v1", "X-Faces-Blurred": str(count)})


def privacy_image_response(canvas, original):
    if not FACE_BLUR_ENABLED:
        output = BytesIO()
        canvas.save(output, format="PNG")
        return privacy_response((output.getvalue(), 0))
    try:
        return privacy_response(FACE_PRIVACY.render(canvas, original))
    except PrivacyUnavailable as error:
        raise HTTPException(503, "Image withheld: face privacy processing is unavailable",
                            headers={"Cache-Control": "no-store"}) from error


@app.get("/runs/{run_id}/{filename}")
def private_capture_image(run_id: str, filename: str):
    folder = (RUNS_DIR / run_id).resolve()
    if folder.parent != RUNS_DIR.resolve() or not folder.is_dir():
        raise HTTPException(404, "Capture not found")
    if not re.fullmatch(r"(?:original|combined_overlay)\.(?:jpg|jpeg|png|webp)", filename, re.I):
        raise HTTPException(404, "Image not found")
    path = inside_file(folder, filename)
    if path is None:
        raise HTTPException(404, "Image not found")
    if not FACE_BLUR_ENABLED:
        return FileResponse(path, headers={**PRIVACY_HEADERS, "X-Faces-Blurred": "0"})
    manifest = run_manifest(folder)
    original = inside_file(folder, manifest.get("saved_original")) if manifest else None
    if original is None:
        original = next((p for p in (inside_file(folder, "original." + ext)
                        for ext in ("png", "jpg", "jpeg", "webp")) if p is not None), None)
    if original is None:
        raise HTTPException(409, "Image withheld: its source photograph is unavailable")
    try:
        return privacy_response(FACE_PRIVACY.file(path, original))
    except PrivacyUnavailable as error:
        raise HTTPException(503, "Image withheld: face privacy processing is unavailable",
                            headers={"Cache-Control": "no-store"}) from error

app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def read_root():
    return FileResponse(FRONTEND_DIR / "index.html")


# Mission board: read-only GitHub project items, shared with the voice command.
from jarvis.assistant.mission_board import BoardError, board as mission_board, page_payload, failure_message, settings as board_settings

BOARD_CACHE_SECONDS = 60


@app.get("/board")
def board_page():
    return FileResponse(FRONTEND_DIR / "board.html", headers={"Cache-Control": "no-store"})


@app.get("/api/board")
def board_data(refresh: bool = False):
    headers = {"Cache-Control": "private, no-store"}
    try:
        data = mission_board(max_age=0 if refresh else BOARD_CACHE_SECONDS)
    except BoardError as error:
        return Response(json.dumps({"error": failure_message(error), "project_url": board_settings()["project_url"]}),
                        status_code=503, media_type="application/json", headers=headers)
    return Response(json.dumps(page_payload(data), ensure_ascii=False), media_type="application/json", headers=headers)


# Live video reuses the existing loopback feed. It never opens hardware or records.
LIVE_FEED_URL = 'http://127.0.0.1:8766/stream.mjpg'
MAX_LIVE_FRAME_BYTES = 12 * 1024 * 1024


def live_preview_jpeg(data):
    """Resize only the in-memory website preview; shared captures stay native."""
    try:
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 16000000:
                raise ValueError('Unexpected camera frame size')
            # JPEG decoder downsampling avoids decoding full 1440p pixels first.
            image.draft('RGB', (1280, 720))
            image.thumbnail((1280, 720), Image.Resampling.BILINEAR)
            if image.mode != 'RGB':
                image = image.convert('RGB')
            output = BytesIO()
            image.save(output, format='JPEG', quality=60, subsampling=2)
            return output.getvalue()
    except OSError as error:
        raise ValueError('Invalid live camera frame') from error


def live_frames(upstream, transform=None):
    """Forward source frames, optionally transforming the website preview only."""
    buffer = bytearray()
    try:
        while chunk := upstream.read1(65536):
            buffer.extend(chunk)
            while True:
                start = buffer.find(b'\xff\xd8')
                if start < 0:
                    buffer[:] = buffer[-1:]
                    break
                if start:
                    del buffer[:start]
                end = buffer.find(b'\xff\xd9', 2)
                if end < 0:
                    if len(buffer) > MAX_LIVE_FRAME_BYTES:
                        return
                    break
                if end + 2 > MAX_LIVE_FRAME_BYTES:
                    return
                image = bytes(buffer[:end + 2])
                del buffer[:end + 2]
                if transform is not None:
                    image = transform(image)
                yield (b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ' +
                       str(len(image)).encode() + b'\r\n\r\n' + image + b'\r\n')
    except (OSError, ValueError):
        return
    finally:
        upstream.close()


@app.get('/api/live/stream.mjpg')
def live_video():
    # Do not introduce a live-video bypass if stored-image face privacy is enabled.
    if FACE_BLUR_ENABLED:
        raise HTTPException(503, 'Live viewing is unavailable while face privacy is enabled.',
                            headers={'Cache-Control': 'private, no-store'})
    try:
        upstream = urlopen(LIVE_FEED_URL, timeout=8)
    except OSError as error:
        raise HTTPException(503, 'The camera feed is unavailable. Try again later.',
                            headers={'Cache-Control': 'private, no-store'}) from error
    content_type = upstream.headers.get('Content-Type', '').lower()
    if not content_type.startswith('multipart/x-mixed-replace'):
        upstream.close()
        raise HTTPException(503, 'The camera feed is unavailable.',
                            headers={'Cache-Control': 'private, no-store'})
    return StreamingResponse(live_frames(upstream, transform=live_preview_jpeg),
                             media_type='multipart/x-mixed-replace; boundary=frame',
                             headers={'Cache-Control': 'private, no-store',
                                      'X-Accel-Buffering': 'no',
                                      'X-Content-Type-Options': 'nosniff'},
                             background=BackgroundTask(upstream.close))


def sam3_settings():
    """Read literal settings without importing SAM3 or running model inference."""
    settings = {}
    try:
        tree = ast.parse(SAM3_SOURCE.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in {"prompts", "palette"}:
                        try:
                            settings[target.id] = ast.literal_eval(node.value)
                        except (ValueError, TypeError):
                            pass
    except (OSError, SyntaxError, UnicodeError):
        pass
    prompts = settings.get("prompts", [])
    prompts = list(dict.fromkeys(p for p in prompts if isinstance(p, str) and p)) if isinstance(prompts, (list, tuple)) else []
    if prompts:
        prompts = list(dict.fromkeys([*prompts, *configured_rule_prompts(OBJECT_RULES_CONFIG)]))
    palette = settings.get("palette", [])
    palette = [tuple(c) for c in palette if isinstance(c, (list, tuple)) and len(c) == 3 and all(isinstance(v, int) and 0 <= v <= 255 for v in c)] if isinstance(palette, (list, tuple)) else []
    return prompts, palette


def canonical_category(prompt):
    if prompt == "litter":
        return "garbage"
    if prompt == "loose sheets of paper":
        return "paper"
    if isinstance(prompt, str) and prompt.strip().casefold() in {
        'mac mini', 'small square silver computer with rounded corners'
    }:
        return 'mac mini'
    return prompt


def category_label(prompt):
    category = canonical_category(prompt)
    return 'Mac mini' if category == 'mac mini' else category.replace('_', ' ')


@app.get("/api/mask-categories")
def get_mask_categories():
    prompts, _ = sam3_settings()
    return {"categories": list(dict.fromkeys(canonical_category(p) for p in prompts)), "source_available": bool(prompts)}


def inside_file(folder, relative):
    if not isinstance(relative, str) or not relative:
        return None
    candidate = (folder / relative).resolve()
    return candidate if candidate.is_relative_to(folder.resolve()) and candidate.is_file() else None


def run_manifest(folder):
    try:
        value = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        if isinstance(value, dict) and isinstance(value.get("detections"), list):
            return value
    except (OSError, ValueError, UnicodeError):
        pass
    return None


def manifest_categories(manifest):
    prompts = manifest.get("prompts", [])
    prompts = prompts if isinstance(prompts, list) else []
    detected = [d.get("prompt") for d in manifest["detections"] if isinstance(d, dict)]
    return list(dict.fromkeys(canonical_category(p) for p in [*prompts, *detected] if isinstance(p, str) and p))


def draw_mask_contours(canvas, outlines, width=1):
    """Draw the boundaries of every mask component and hole without changing masks."""
    import cv2
    import numpy as np
    pixels = np.array(canvas.convert("RGB"))
    for mask, color in outlines:
        binary = np.array(mask.convert("L"))
        contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(pixels, contours, -1, color, width, lineType=cv2.LINE_8)
    return Image.fromarray(pixels)


@app.get("/api/overlay/{run_id}")
def filtered_overlay(run_id: str, categories: list[str] | None = Query(None)):
    folder = (RUNS_DIR / run_id).resolve()
    if folder.parent != RUNS_DIR.resolve() or not folder.is_dir():
        raise HTTPException(404, "Capture not found")
    manifest = run_manifest(folder)
    if manifest is None:
        raise HTTPException(409, "This capture has no individual mask manifest")
    prompts = manifest_categories(manifest)
    requested = set(prompts if categories is None else (canonical_category(c) for c in categories if c))
    configured, palette = sam3_settings()
    if not requested.issubset(set(prompts) | {canonical_category(p) for p in configured}):
        raise HTTPException(400, "Unknown mask category")
    original = inside_file(folder, manifest.get("saved_original"))
    if original is None:
        raise HTTPException(409, "The saved original is unavailable")
    try:
        with Image.open(original) as image:
            canvas = image.convert("RGB")
        annotations, outlines = [], []
        for detection in manifest["detections"]:
            if not isinstance(detection, dict) or not isinstance(detection.get("prompt"), str) or canonical_category(detection["prompt"]) not in requested:
                continue
            mask_path = inside_file(folder, detection.get("raw_mask"))
            if mask_path is None:
                raise HTTPException(409, "An individual mask is unavailable for this capture")
            category_index = prompts.index(canonical_category(detection["prompt"]))
            index = detection.get("index", 0)
            index = index if isinstance(index, int) else 0
            color = palette[(category_index * 7 + index) % len(palette)] if palette else (201, 237, 155)
            with Image.open(mask_path) as mask_image:
                mask = mask_image.convert("L").point(lambda value: 255 if value else 0)
            if mask.size != canvas.size:
                raise HTTPException(409, "The saved mask dimensions do not match the capture")
            tinted = Image.blend(canvas, Image.new("RGB", canvas.size, color), 0.22)
            canvas = Image.composite(tinted, canvas, mask)
            outlines.append((mask, color))
            box = mask.getbbox()
            if box is not None:
                label = category_label(detection["prompt"])
                annotations.append((box, label, color))
        canvas = draw_mask_contours(canvas, outlines)
        draw = ImageDraw.Draw(canvas)
        for box, label, color in annotations:
            draw.text((box[0] + 4, max(2, box[1] - 14)), label, fill=color, stroke_width=2, stroke_fill=(0, 0, 0))
        return privacy_image_response(canvas, original)
    except (OSError, ValueError) as error:
        raise HTTPException(409, "Saved mask data could not be rendered") from error


@app.get("/api/latest")
def get_latest_runs(day: str | None = None, limit: int = 46):
    zone, zone_name = room_timezone()
    if not 1 <= limit <= 200:
        raise HTTPException(400, "Limit must be between 1 and 200")
    if day is not None:
        try:
            if date.fromisoformat(day).isoformat() != day:
                raise ValueError("Use YYYY-MM-DD")
        except ValueError as error:
            raise HTTPException(400, "Choose a valid date in YYYY-MM-DD format") from error
    if not RUNS_DIR.is_dir():
        return {"runs": [], "day": day, "timezone": zone_name}
    folders = (p for p in RUNS_DIR.iterdir() if p.is_dir())
    results = []
    for folder in folders:
        try:
            files = list(folder.iterdir())
        except OSError:
            continue
        original = next((p.name for p in files if p.is_file() and p.name.lower().startswith("original.")), None)
        overlay = next((p.name for p in files if p.is_file() and p.name.lower().startswith("combined_overlay.")), None)
        if not (original or overlay):
            continue
        change_log = None
        try:
            value = json.loads((folder / "changes.json").read_text(encoding="utf-8"))
            if isinstance(value, dict):
                change_log = value
        except (OSError, ValueError, UnicodeError):
            pass
        manifest = run_manifest(folder)
        stamp = None
        if manifest and isinstance(manifest.get("captured_at"), str):
            try:
                stamp = datetime.fromisoformat(manifest["captured_at"].replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=zone)
                stamp = stamp.astimezone(zone)
            except ValueError:
                pass
        if stamp is None:
            try:
                stamp = datetime.strptime(folder.name[:19], "%Y-%m-%d_%H-%M-%S").replace(tzinfo=zone)
            except ValueError:
                pass
        if day is not None and (stamp is None or stamp.date().isoformat() != day):
            continue
        captured_at = stamp.isoformat() if stamp else None
        categories = manifest_categories(manifest) if manifest else []
        counts = {category: sum(1 for d in manifest["detections"] if isinstance(d, dict) and canonical_category(d.get("prompt")) == category) for category in categories} if manifest else {}
        filterable = bool(manifest is not None and inside_file(folder, manifest.get("saved_original")) and all(isinstance(d, dict) and isinstance(d.get("prompt"), str) and inside_file(folder, d.get("raw_mask")) for d in manifest["detections"]))
        results.append({"folder": folder.name, "captured_at": captured_at,
                        "mask_categories": categories, "category_counts": counts,
                        "mask_filterable": filterable,
                        "scheduled_checks": manifest.get("scheduled_checks", []) if manifest else [],
                        "change_log": change_log,
                        "original": f"/runs/{folder.name}/{original}?privacy={IMAGE_PRIVACY_VERSION}" if original else None,
                        "overlay": f"/runs/{folder.name}/{overlay}?privacy={IMAGE_PRIVACY_VERSION}" if overlay else None})
    results.sort(key=lambda run: (run["captured_at"] or "", run["folder"]), reverse=True)
    # A selected day includes every saved frame, even when manual captures
    # take it beyond the 46 scheduled pictures. The default remains bounded.
    return {"runs": results if day is not None else results[:limit],
            "day": day, "timezone": zone_name}


@app.get("/api/object-monitor")
def get_object_monitor(limit: int = Query(50, ge=1, le=200),
                       before: int | None = Query(None, ge=1)):
    """Return the newest page before a stable line cursor, plus inventory state.

    A bounded deque avoids loading the entire event log into memory. Malformed
    lines, including a partially written final line, do not erase valid history.
    """
    state_path = MONITOR_DIR / "object_state.json"
    events_path = MONITOR_DIR / "events.jsonl"
    state, warnings = {}, []
    updated_at = None
    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(value, dict) and isinstance(value.get("objects", {}), dict):
            state = value
            updated_at = datetime.fromtimestamp(state_path.stat().st_mtime, timezone.utc).isoformat()
        else:
            warnings.append("The saved inventory is not readable; history can still be explored.")
    except FileNotFoundError:
        pass
    except (OSError, ValueError, UnicodeError):
        warnings.append("The saved inventory is unavailable; history can still be explored.")

    page = deque(maxlen=limit)
    total, eligible, history_id = 0, 0, None
    try:
        with events_path.open(encoding="utf-8", errors="replace") as source:
            history_id = str(os.fstat(source.fileno()).st_ino)
            for sequence, line in enumerate(source, 1):
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict) or not isinstance(event.get("event"), str) or event["event"] not in EVENT_TYPES:
                    continue
                total += 1
                if before is None or sequence < before:
                    eligible += 1
                    page.append({**event, "sequence": sequence})
    except FileNotFoundError:
        pass
    except OSError:
        warnings.append("Monitoring history is temporarily unavailable. Try refreshing.")
    events = list(page)
    return {"last_run_id": state.get("last_run_id"), "person_count": state.get("person_count"),
            "objects": state.get("objects", {}), "state_available": bool(state),
            "updated_at": updated_at, "recent_events": events, "total_events": total,
            "has_more": eligible > len(events),
            "next_before": events[0]["sequence"] if events and eligible > len(events) else None,
            "history_id": history_id, "warnings": warnings}


def room_timezone():
    try:
        name = os.environ.get("TZ") or Path('/etc/timezone').read_text().strip()
        return ZoneInfo(name), name
    except (OSError, ValueError, KeyError):
        return timezone.utc, 'UTC'


def saved_json(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, UnicodeError):
        return {}


def person_count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


@app.get('/api/occupancy')
def get_occupancy(day: str | None = Query(None, max_length=10)):
    """Daily observed counts, without carrying old values across unobserved hours."""
    zone, zone_name = room_timezone()
    today = datetime.now(zone).date()
    try:
        selected_day = date.fromisoformat(day) if day else today
        if day and selected_day.isoformat() != day:
            raise ValueError('Use YYYY-MM-DD')
    except ValueError as error:
        raise HTTPException(400, 'Choose a valid date in YYYY-MM-DD format') from error
    start = datetime.combine(selected_day, time.min, zone)
    end = datetime.combine(selected_day + timedelta(days=1), time.min, zone)
    observations, represented_events, warnings = {}, set(), []

    def add(key, stamp, count, source, run_id=None):
        count = person_count(count)
        if count is None or not isinstance(stamp, str):
            return
        try:
            observed = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
            if observed.tzinfo is None:
                observed = observed.replace(tzinfo=zone)
            observed = observed.astimezone(zone)
        except ValueError:
            return
        observations[key] = {'time': observed.isoformat(), 'count': count,
                             'hour': observed.hour + observed.minute / 60 + observed.second / 3600,
                             'source': source, 'run_id': run_id}

    state = saved_json(MONITOR_DIR / 'object_state.json')
    try:
        folders = list(RUNS_DIR.iterdir()) if RUNS_DIR.is_dir() else []
        for folder in folders:
            if not folder.is_dir():
                continue
            manifest = saved_json(folder / 'manifest.json')
            report = saved_json(folder / 'changes.json')
            changes = report.get('changes', [])
            changes = changes if isinstance(changes, list) else []
            count = person_count(report.get('person_count'))
            last_change = None
            for event in changes:
                if not isinstance(event, dict) or event.get('event') != 'person_count_changed':
                    continue
                data = event.get('data', {})
                value = person_count(data.get('current')) if isinstance(data, dict) else None
                if value is not None:
                    last_change = event
                    if isinstance(event.get('time'), str):
                        represented_events.add((event['time'], value))
            if count is None and last_change:
                count = person_count(last_change['data'].get('current'))
            if count is None and state.get('last_run_id') == folder.name:
                count = person_count(state.get('person_count'))
            stamp = report.get('observed_at') or manifest.get('captured_at')
            if not stamp:
                try:
                    stamp = datetime.strptime(folder.name[:19], '%Y-%m-%d_%H-%M-%S').replace(tzinfo=zone).isoformat()
                except ValueError:
                    stamp = last_change.get('time') if last_change else None
            add('capture:' + folder.name, stamp, count, 'capture', folder.name)
    except OSError:
        warnings.append('Some saved captures are temporarily unavailable.')

    try:
        with (MONITOR_DIR / 'events.jsonl').open(encoding='utf-8', errors='replace') as source:
            for sequence, line in enumerate(source, 1):
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict) or event.get('event') != 'person_count_changed':
                    continue
                data = event.get('data', {})
                count = person_count(data.get('current')) if isinstance(data, dict) else None
                if isinstance(event.get('time'), str) and (event['time'], count) not in represented_events:
                    add('event:' + str(sequence), event.get('time'), count, 'monitor event')
    except FileNotFoundError:
        pass
    except OSError:
        warnings.append('Some saved count events are temporarily unavailable.')

    ordered = sorted(observations.values(), key=lambda point: datetime.fromisoformat(point['time']).timestamp())
    points = [point for point in ordered if start <= datetime.fromisoformat(point['time']) < end]
    return {'day': selected_day.isoformat(), 'today': today.isoformat(), 'timezone': zone_name,
            'start': start.isoformat(), 'end': end.isoformat(), 'observations': points,
            'peak': max((point['count'] for point in points), default=None),
            'latest_observation': ordered[-1] if ordered else None, 'warnings': warnings}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True,
                app_dir=str(BASE_DIR / "backend"), reload_dirs=[str(BASE_DIR)])


# Read-only scheduler telemetry; cache process queries across browser polls.
_runtime_cache = (0, {})


def capture_runtime():
    global _runtime_cache
    tick = clock_time.monotonic()
    if tick - _runtime_cache[0] < 10:
        return _runtime_cache[1]
    units = {}
    try:
        result = subprocess.run([
            "systemctl", "--user", "show", "jarvis-capture.timer",
            "jarvis-capture.service", "jarvis-sam3.service",
            "--property=Id,ActiveState,Result,NextElapseUSecRealtime,TimersCalendar"
        ], capture_output=True, text=True, timeout=3, check=True)
        for block in result.stdout.strip().split("\n\n"):
            unit = {"calendar": []}
            for line in block.splitlines():
                key, _, value = line.partition("=")
                if key == "TimersCalendar":
                    match = re.search(r"OnCalendar=(.*?) ; next_elapse=", value)
                    if match:
                        unit["calendar"].append(match.group(1).strip())
                else:
                    unit[key] = value
            if unit.get("Id"):
                units[unit["Id"]] = unit
        link = Path.home() / ".config/systemd/user/timers.target.wants/jarvis-capture.timer"
        if link.is_symlink():
            units["enabled_since"] = datetime.fromtimestamp(link.lstat().st_mtime, timezone.utc).isoformat()
    except (OSError, subprocess.SubprocessError):
        units = {}
    _runtime_cache = (tick, units)
    return units


def capture_slots(day, expressions):
    """Expand the supported daily timer rules; never guess an unknown schedule."""
    slots, zone_name = set(), None
    for expression in expressions:
        match = re.fullmatch(r"(?:(Mon\.\.Fri) )?\*-\*-\* (\d{2}(?:\.\.\d{2})?):([\d,/]+):00 ([A-Za-z_]+/[A-Za-z_/]+)", expression)
        if not match:
            raise ValueError("Unsupported capture timer rule")
        weekdays, hours, minutes, name = match.groups()
        if zone_name and zone_name != name:
            raise ValueError("Capture timer timezones disagree")
        zone_name = name
        zone = ZoneInfo(name)
        if ".." in hours:
            first, last = map(int, hours.split(".."))
            hours = range(first, last + 1)
        else:
            hours = [int(hours)]
        if "/" in minutes:
            first, step = map(int, minutes.split("/"))
            if not 1 <= step <= 60:
                raise ValueError("Invalid timer interval")
            minutes = range(first, 60, step)
        else:
            minutes = [int(value) for value in minutes.split(",")]
        if weekdays and day.weekday() >= 5:
            continue
        for hour in hours:
            for minute in minutes:
                slots.add(datetime.combine(day, time(hour, minute), zone))
    if zone_name is None:
        raise ValueError("No capture schedule")
    return sorted(slots), zone_name


def status_stamp(value, zone):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.replace(tzinfo=zone) if stamp.tzinfo is None else stamp.astimezone(zone)
    except ValueError:
        match = re.search(r"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})", value)
        return datetime.fromisoformat("T".join(match.groups())).replace(tzinfo=zone) if match else None


def build_capture_status(now, runtime, footage_dir, runs_dir):
    timer = runtime.get("jarvis-capture.timer", {})
    zone, zone_name = room_timezone()
    try:
        expressions = timer.get("calendar", [])
        if expressions:
            zone = ZoneInfo(expressions[0].split()[-1])
        now = now.astimezone(zone)
        slots, zone_name = capture_slots(now.date(), expressions)
    except (ValueError, KeyError):
        return {"state": "unavailable", "message": "The capture schedule could not be verified.",
                "checked_at": now.isoformat(), "timezone": zone_name}
    photos = []
    try:
        for path in footage_dir.iterdir():
            if path.suffix.lower() not in (".jpg", ".jpeg") or not path.is_file() or not path.stat().st_size:
                continue
            stamp = None
            for pattern in ("%Y-%m-%d_%H-%M-%S_%f", "%Y-%m-%d_%H-%M-%S", "%Y-%m-%d-%H_%M_%S"):
                try:
                    stamp = datetime.strptime(path.stem, pattern).replace(tzinfo=zone)
                    break
                except ValueError:
                    pass
            if stamp is not None and stamp <= now:
                report = saved_json(runs_dir / path.stem / "changes.json")
                count = person_count(report.get("person_count"))
                photos.append({"time": stamp, "count": count, "complete": count is not None})
    except OSError:
        return {"state": "unavailable", "message": "The saved picture archive could not be checked.",
                "checked_at": now.isoformat(), "timezone": zone_name}
    photos.sort(key=lambda photo: photo["time"])
    today = [photo for photo in photos if photo["time"].date() == now.date()]
    # Match one picture during the minute after each scheduled trigger. Extra
    # manual pictures do not inflate scheduled-slot progress.
    matched = [(slot, next((photo for photo in today if slot <= photo["time"] < slot + timedelta(minutes=1)), None)) for slot in slots]
    enabled_since = status_stamp(runtime.get("enabled_since"), zone)
    due = [(slot, photo) for slot, photo in matched if slot + timedelta(minutes=1) <= now and (enabled_since is None or slot >= enabled_since)]
    missed = sum(photo is None for _, photo in due)
    latest = photos[-1] if photos else None
    analysis = "none"
    if latest:
        analysis = "complete" if latest["complete"] else "delayed" if now - latest["time"] > timedelta(minutes=15) else "processing"
    delayed_slots = any(photo and not photo["complete"] and now - photo["time"] > timedelta(minutes=15) for _, photo in matched)
    within_hours = bool(slots) and slots[0] <= now < slots[-1] + timedelta(minutes=1)
    watcher = runtime.get("jarvis-sam3.service", {}).get("ActiveState")
    capture = runtime.get("jarvis-capture.service", {})
    state, message = "waiting", "Waiting for the next scheduled picture."
    if timer.get("ActiveState") != "active":
        state, message = "paused", "Automatic capture is paused."
    elif not slots:
        state, message = "outside_hours", "Weekend photography is disabled. Capture resumes Monday."
    elif watcher != "active":
        state, message = "problem", "Picture analysis is not running."
    elif analysis == "delayed" or delayed_slots:
        state, message = "problem", "A saved picture has waited over 15 minutes for analysis."
    elif capture.get("ActiveState") == "activating":
        state, message = "capturing", "Taking the scheduled picture."
    elif within_hours and (missed or capture.get("Result", "success") != "success"):
        state, message = "problem", "A scheduled picture is missing or the last capture failed."
    elif analysis == "processing":
        state, message = "processing", "Picture saved; waiting for its people-count analysis."
    elif not within_hours:
        state, message = "outside_hours", "Outside scheduled capture hours."
    next_stamp = status_stamp(timer.get("NextElapseUSecRealtime"), zone) if timer.get("ActiveState") == "active" else None
    return {"state": state, "message": message, "checked_at": now.isoformat(),
            "timezone": zone_name, "window_start": slots[0].isoformat() if slots else None, "window_end": slots[-1].isoformat() if slots else None,
            "schedule_days": "Monday-Friday" if all(e.startswith("Mon..Fri ") for e in expressions) else "Every day",
            "next_capture": next_stamp.isoformat() if next_stamp else None,
            "last_capture": latest["time"].isoformat() if latest else None,
            "analysis": analysis, "people_count": latest["count"] if latest else None,
            "planned_today": len(slots), "captured_today": sum(photo is not None for _, photo in matched),
            "processed_today": sum(photo is not None and photo["complete"] for _, photo in matched),
            "other_pictures_today": len(today) - sum(photo is not None for _, photo in matched),
            "missed_today": missed}


@app.get("/api/object-rules")
def get_object_rules():
    checks = evaluate_object_rules(datetime.now(timezone.utc), path=OBJECT_RULES_CONFIG)
    try:
        schedule = load_object_rules(OBJECT_RULES_CONFIG)
    except (OSError, ValueError, KeyError, TypeError):
        schedule = None
    return {"timezone": "America/Los_Angeles", "checks": checks, "schedule": schedule}


@app.get("/api/capture-status")
def get_capture_status():
    return build_capture_status(datetime.now(timezone.utc), capture_runtime(), JARVIS_DIR / "Footage", RUNS_DIR)


def inspection_capture(run_id):
    folder = (RUNS_DIR / run_id).resolve()
    if folder.parent != RUNS_DIR.resolve() or not folder.is_dir():
        raise HTTPException(404, "Capture not found")
    manifest = run_manifest(folder)
    if manifest is None:
        raise HTTPException(409, "Individual detections are unavailable for this older capture")
    original = inside_file(folder, manifest.get("saved_original"))
    if original is None:
        raise HTTPException(409, "The saved original is unavailable")
    try:
        with Image.open(original) as image:
            size = image.size
    except (OSError, ValueError) as error:
        raise HTTPException(409, "The saved original could not be read") from error
    detections = []
    for ordinal, value in enumerate(manifest['detections']):
        if not isinstance(value, dict) or not isinstance(value.get('prompt'), str):
            continue
        box = value.get('box')
        if not isinstance(box, list) or len(box) != 4 or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in box):
            continue
        box = [max(0, min(float(v), size[i % 2])) for i, v in enumerate(box)]
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        score = value.get('score')
        score = score if isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score) and 0 <= score <= 1 else None
        index = value.get('index', 0)
        index = index if isinstance(index, int) and not isinstance(index, bool) and index >= 0 else ordinal
        detections.append({'id': ordinal, 'category': canonical_category(value['prompt']), 'number': index + 1,
                           'score': score, 'box': box,
                           'mask_available': inside_file(folder, value.get('raw_mask')) is not None})
    return folder, manifest, original, size, detections


@app.get('/api/detections/{run_id}')
def get_detections(run_id: str):
    folder, manifest, original, size, detections = inspection_capture(run_id)
    for detection in detections:
        detection['outline'] = mask_outline(folder, manifest['detections'][detection['id']], size) if detection['mask_available'] else None
    return {'run_id': run_id, 'width': size[0], 'height': size[1], 'detections': detections}


# Outlines sent to the Depth checker by /api/detections: enough detail to follow a person, small enough to load fast.
OUTLINE_MAX_SHAPES = 8  # largest separate pieces kept per mask (a person can be split by a desk or chair)
OUTLINE_MIN_POINTS = 3  # fewer corners than a triangle cannot be drawn as a shape
OUTLINE_MIN_TOLERANCE_PX = 1.0  # smallest simplification, in picture pixels
OUTLINE_TOLERANCE_RATIO = .002  # simplification as a share of the outline's length


def mask_outline(folder, value, size):
    """Simplified outer edges of a saved mask in picture pixels, or None so the page uses the box."""
    import cv2
    import numpy as np
    try:
        mask = inspection_mask(folder, value, size)
    except HTTPException:
        return None
    contours, _ = cv2.findContours(np.array(mask), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    polygons = []
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:OUTLINE_MAX_SHAPES]:
        tolerance = max(OUTLINE_MIN_TOLERANCE_PX, OUTLINE_TOLERANCE_RATIO * cv2.arcLength(contour, True))
        points = cv2.approxPolyDP(contour, tolerance, True).reshape(-1, 2)
        if len(points) >= OUTLINE_MIN_POINTS:
            polygons.append(points.tolist())
    return polygons or None


def inspection_mask(folder, value, size):
    path = inside_file(folder, value.get('raw_mask'))
    if path is None:
        raise HTTPException(409, 'The selected individual mask is unavailable')
    try:
        with Image.open(path) as image:
            mask = image.convert('L').point(lambda value: 255 if value else 0)
        if mask.size != size:
            raise HTTPException(409, 'The saved mask dimensions do not match the picture')
        return mask
    except (OSError, ValueError) as error:
        raise HTTPException(409, 'The saved mask could not be read') from error


@app.get('/api/detections/{run_id}/hit')
def hit_detection(run_id: str, x: int, y: int, categories: list[str] | None = Query(None)):
    folder, manifest, original, size, detections = inspection_capture(run_id)
    if not (0 <= x < size[0] and 0 <= y < size[1]):
        raise HTTPException(400, 'Choose a point inside the picture')
    requested = set(manifest_categories(manifest) if categories is None else (canonical_category(c) for c in categories))
    if not requested.issubset(set(manifest_categories(manifest)) | {canonical_category(p) for p in sam3_settings()[0]} | {''}):
        raise HTTPException(400, 'Unknown mask category')
    hits = []
    for detection in detections:
        if detection['category'] not in requested or not detection['mask_available']:
            continue
        mask = inspection_mask(folder, manifest['detections'][detection['id']], size)
        if mask.getpixel((x, y)):
            hits.append(detection)
    hits.sort(key=lambda detection: ((detection['box'][2] - detection['box'][0]) * (detection['box'][3] - detection['box'][1]), -(detection['score'] or 0), detection['id']))
    return {'selected_id': hits[0]['id'] if hits else None, 'hit_ids': [item['id'] for item in hits]}


@app.get('/api/detections/{run_id}/{detection_id}/highlight')
def highlight_detection(run_id: str, detection_id: int):
    folder, manifest, original, size, detections = inspection_capture(run_id)
    detection = next((item for item in detections if item['id'] == detection_id), None)
    if detection is None:
        raise HTTPException(404, 'Detection not found in this picture')
    mask = inspection_mask(folder, manifest['detections'][detection_id], size)
    try:
        with Image.open(original) as image:
            original_image = image.convert('RGB')
        dimmed = Image.blend(original_image, Image.new('RGB', size, (0, 0, 0)), .63)
        tinted = Image.blend(original_image, Image.new('RGB', size, (199, 180, 139)), .10)
        canvas = Image.composite(tinted, dimmed, mask)
        canvas = draw_mask_contours(canvas, [(mask, (235, 216, 174))], width=1)
        draw = ImageDraw.Draw(canvas)
        label = f"{category_label(detection['category'])} {detection['number']}"
        box = mask.getbbox()
        if box is not None:
            draw.text((box[0] + 3, max(2, box[1] - 14)), label, fill=(255, 239, 206), stroke_width=2, stroke_fill=(0, 0, 0))
        return privacy_image_response(canvas, original)
    except (OSError, ValueError) as error:
        raise HTTPException(409, 'The selected mask could not be highlighted') from error


@app.post('/api/depth-gap/{run_id}')
def measure_depth_gap(run_id: str, request: DepthGapRequest):
    ids = request.detection_ids
    if len(ids) != 2 or ids[0] == ids[1] or any(value < 0 for value in ids):
        raise HTTPException(400, 'Choose exactly two different detected objects')
    folder, manifest, original, size, detections = inspection_capture(run_id)
    available = {value['id']: value for value in detections if value['mask_available']}
    if any(value not in available for value in ids):
        raise HTTPException(409, 'One selected object has no saved mask')
    artifact_path = inside_file(folder, 'depth_gap.npz')
    if artifact_path is None:
        raise HTTPException(409, 'Metric depth is not ready for this capture yet')

    try:
        import numpy as np
        from jarvis.vision.object_gap import surface_gap

        with np.load(artifact_path, allow_pickle=False) as artifact:
            depth = np.asarray(artifact['depth'], dtype=np.float32)
            intrinsics = np.asarray(artifact['intrinsics'], dtype=np.float64)
            diagonal_fov = float(artifact['diagonal_fov_degrees'])
        if depth.ndim != 2 or depth.size == 0:
            raise ValueError('Saved depth map is empty')

        masks = []
        for detection_id in ids:
            mask = inspection_mask(folder, manifest['detections'][detection_id], size)
            mask = mask.resize((depth.shape[1], depth.shape[0]), Image.Resampling.NEAREST)
            masks.append(np.asarray(mask, dtype=np.uint8) > 0)
        result = surface_gap(depth, masks[0], masks[1], intrinsics)
    except HTTPException:
        raise
    except (ImportError, KeyError, OSError, TypeError, ValueError,
            EOFError, zipfile.BadZipFile) as error:
        raise HTTPException(409, 'Metric depth data is unavailable or invalid') from error

    return {
        'run_id': run_id,
        'objects': [{'id': value, 'category': available[value]['category'],
                     'number': available[value]['number']} for value in ids],
        **result,
        'diagonal_fov_degrees': diagonal_fov,
        'estimate': True,
    }

@app.get('/api/daily-review')
def get_daily_review(start: str, end: str):
    from daily_review import review_runs
    try:
        return review_runs(RUNS_DIR, start, end, canonical_category, room_timezone()[0])
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


class RfidScanRequest(BaseModel):
    tag_uid: str
    occurred_at: str | None = None
    event_id: str | None = None
    room_id: int | None = None
    device_id: str | None = None


@app.post("/api/rfid/scan")
def post_rfid_scan(scan: RfidScanRequest, x_api_key: str | None = Header(default=None)):
    expected = os.environ.get("JARVIS_RFID_API_KEY", "").strip()
    if not expected:
        raise HTTPException(503, "RFID API key is not configured on Jarvis")
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(401, "Invalid or missing X-API-Key")
    try:
        return tag_store.record_tap(
            scan.tag_uid,
            occurred_at=scan.occurred_at,
            event_id=scan.event_id,
            room_id=scan.room_id,
            device_id=scan.device_id,
        )
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.get("/api/rfid/status")
def get_rfid_status():
    return tag_store.get_status()
