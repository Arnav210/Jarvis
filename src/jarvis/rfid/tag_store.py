#!/usr/bin/env python3
"""Local RFID tag registry and tap check-in/check-out state store."""

from __future__ import annotations

# Allow dedicated runtime interpreters to execute this source file directly.
if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import contextlib
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import uuid

MAX_EVENTS = 500
MAX_SEEN_IDS = 1000


def _project_dir() -> Path:
    return Path(os.environ.get("JARVIS_HOME", Path.home() / "Jarvis"))


def _state_dir() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "jarvis"


def tags_file() -> Path:
    override = os.environ.get("JARVIS_RFID_TAGS_FILE")
    return Path(override) if override else _project_dir() / "data" / "rfid_tags.json"


def state_file() -> Path:
    override = os.environ.get("JARVIS_RFID_STATE_FILE")
    return Path(override) if override else _state_dir() / "rfid_state.json"


def utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@contextlib.contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_suffix(path.suffix + ".lock")
    with lock_path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _read_json(path: Path, default: dict) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (FileNotFoundError, OSError, ValueError):
        pass
    return json.loads(json.dumps(default))


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _default_state() -> dict:
    return {
        "checked_in": {},
        "last_tap": None,
        "events": [],
        "seen_event_ids": [],
    }


def register_tag(tag_uid: str, name: str, user_id: str | None = None) -> dict:
    uid = str(tag_uid).strip()
    display_name = name.strip()
    if not uid:
        raise ValueError("tag_uid must not be empty")
    if not display_name:
        raise ValueError("name must not be empty")
    resolved_id = (user_id or display_name).strip().lower()

    path = tags_file()
    with _locked(path):
        tags = _read_json(path, {})
        entry = {"user_id": resolved_id, "name": display_name}
        tags[uid] = entry
        _write_json(path, tags)
    return {"tag_uid": uid, **entry}


def list_tags() -> dict:
    path = tags_file()
    with _locked(path):
        return _read_json(path, {})


def record_tap(
    tag_uid: str,
    *,
    occurred_at: str | None = None,
    event_id: str | None = None,
    room_id: int | None = None,
    device_id: str | None = None,
) -> dict:
    uid = str(tag_uid).strip()
    if not uid:
        raise ValueError("tag_uid must not be empty")
    tap_time = occurred_at or utc_iso_now()
    tap_event_id = str(event_id or uuid.uuid4())

    t_path = tags_file()
    s_path = state_file()
    with _locked(t_path), _locked(s_path):
        tags = _read_json(t_path, {})
        state = {**_default_state(), **_read_json(s_path, _default_state())}

        if tap_event_id in state["seen_event_ids"]:
            existing = next(
                (item for item in reversed(state["events"]) if item.get("event_id") == tap_event_id),
                {"event_id": tap_event_id, "tag_uid": uid},
            )
            return {"status": "accepted", "duplicate": True, "event": existing}

        user = tags.get(uid)
        if not isinstance(user, dict) or not user.get("name"):
            return {"status": "unregistered", "message": f"Unregistered tag {uid}"}

        user_id = str(user.get("user_id") or user["name"].lower())
        user_name = str(user["name"])

        if user_id in state["checked_in"]:
            state["checked_in"].pop(user_id, None)
            event_type = "exit"
        else:
            state["checked_in"][user_id] = {"name": user_name, "since": tap_time}
            event_type = "enter"

        event = {
            "event_id": tap_event_id,
            "tag_uid": uid,
            "user_id": user_id,
            "user_name": user_name,
            "type": event_type,
            "occurred_at": tap_time,
            "room_id": room_id,
            "device_id": device_id,
        }
        state["events"] = (state["events"] + [event])[-MAX_EVENTS:]
        state["seen_event_ids"] = (state["seen_event_ids"] + [tap_event_id])[-MAX_SEEN_IDS:]
        state["last_tap"] = event
        _write_json(s_path, state)

    return {"status": "accepted", "duplicate": False, "event": event}


def get_status() -> dict:
    s_path = state_file()
    with _locked(s_path):
        state = {**_default_state(), **_read_json(s_path, _default_state())}
    return {
        "checked_in": state["checked_in"],
        "checked_in_count": len(state["checked_in"]),
        "last_tap": state["last_tap"],
        "events": state["events"][-20:],
    }


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Manage local RFID tag enrollments.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true", help="List registered tags")
    group.add_argument("--register", nargs=2, metavar=("TAG_UID", "NAME"), help="Bind TAG_UID to NAME")
    args = parser.parse_args()

    if args.list:
        tags = list_tags()
        if not tags:
            print("No RFID tags enrolled.")
        for uid, info in sorted(tags.items()):
            print(f"{uid}: {info.get('name')} ({info.get('user_id')})")
        return 0

    entry = register_tag(args.register[0], args.register[1])
    print(f"Enrolled {entry['tag_uid']} -> {entry['name']} ({entry['user_id']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
