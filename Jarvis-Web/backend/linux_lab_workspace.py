"""Builds the Linux Lab training workspace: a disposable copy of the Jarvis tree.

Each learner gets their own copy of this template (see linux_lab.py). It holds:

* copies of current, tracked Jarvis source files at their real paths, so
  find/grep/less practice uses the code learners will actually edit;
* a constructed, clearly labeled sample capture history in the real
  Masks/runs/<run id>/ layout (original.jpg, combined_overlay.png,
  manifest.json, changes.json, overlays/, raw_masks/). It is not a real
  classroom run and no camera image is used;
* training-only programs under labs/ and a training music adapter that takes
  the same commands as src/jarvis/music/jarvis_spotify.py but plays nothing.

Answers the lab checks against are computed here from the same data, so the
lessons, the files and the grading cannot drift apart.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil

REPO = Path(__file__).resolve().parents[2]

# Current, tracked source files copied into the workspace at the same paths.
# (Older notes used object_monitor/object_monitor/object_monitor.py and a
# separate ~/Jarvis-Web; both moved. Only the current paths appear here.)
SOURCE_FILES = [
    'src/jarvis/vision/object_monitor.py',
    'src/jarvis/vision/sam3_process.py',
    'src/jarvis/assistant/jarvis_assistant.py',
    'Jarvis-Web/backend/server.py',
    'Jarvis-Web/frontend/app.js',
    'Jarvis-Web/frontend/index.html',
    'Jarvis-Web/frontend/style.css',
    'systemd/user/jarvis-capture.timer',
    'systemd/user/jarvis-capture.service',
    'systemd/user/jarvis-sam3.service',
    'systemd/user/jarvis-spotify.service',
]
LAUNCHERS = sorted(p.name for p in (REPO / 'bin').glob('*') if p.is_file() and not p.name.startswith('.'))
SPOTIFY = 'src/jarvis/music/jarvis_spotify.py'
BACKUP = 'object_monitor/backups/object_monitor.py'
SCRIPT = 'labs/report_summary.py'
WATCHER = 'labs/training-watcher/run_sam.sh'

WIDTH, HEIGHT = 640, 360
PROMPTS = ['person', 'laptop', 'phone', 'monitor', 'chair', 'mac mini']  # sam3_process.py

# ----------------------------------------------------------- sample history
# Four 10-minute captures on Tuesday 1 December 2026 (a constructed day).
RUNS = ['2026-12-01_09-50-04_118203', '2026-12-01_10-00-03_640991',
        '2026-12-01_10-10-05_220415', '2026-12-01_10-20-04_512331']
R1, R2, R3, R4 = RUNS
BEFORE_DAY = '2026-12-01_09-40-03_902118'  # recorded as R1's previous capture; not in this sample

# Objects the monitor already tracks: id -> (type, box)
INVENTORY = {
    'laptop_1': ('laptop', [60, 196, 150, 238]),
    'laptop_2': ('laptop', [250, 196, 340, 238]),
    'phone_1': ('phone', [372, 222, 392, 238]),
    'monitor_1': ('monitor', [470, 120, 570, 192]),
    'mac mini_1': ('mac mini', [580, 214, 624, 236]),
    'chair_1': ('chair', [70, 262, 130, 340]),
    'chair_2': ('chair', [270, 262, 330, 340]),
    'chair_3': ('chair', [480, 262, 540, 340]),
}
# Objects that arrive with the class at 10:20 (R4): the 7 new-object events.
ARRIVALS = {
    'laptop_3': ('laptop', [160, 120, 236, 156]),
    'laptop_4': ('laptop', [352, 120, 428, 156]),
    'laptop_5': ('laptop', [20, 120, 96, 156]),
    'phone_2': ('phone', [106, 224, 126, 238]),
    'phone_3': ('phone', [212, 224, 232, 238]),
    'phone_4': ('phone', [436, 132, 456, 146]),
    'chair_4': ('chair', [380, 262, 440, 340]),
}
PEOPLE_R4 = [[40, 150, 96, 330], [150, 150, 206, 330], [214, 150, 270, 330],
             [336, 150, 392, 330], [420, 150, 476, 330], [548, 150, 604, 330]]
PERSON_SCORES = [0.93, 0.91, 0.88, 0.94, 0.86, 0.9]

# What each run's photo shows (object ids present) and its report, if any.
SCENES = {
    R1: {'objects': [o for o in INVENTORY if o != 'chair_2'], 'people': []},
    R2: {'objects': [o for o in INVENTORY if o != 'chair_2'], 'people': []},
    R3: {'objects': list(INVENTORY), 'people': []},
    R4: {'objects': list(INVENTORY) + list(ARRIVALS), 'people': PEOPLE_R4},
}


def missing(object_id):
    return f'{object_id.upper()} MISSING FROM DESIGNATED LOCATION'


def returned(object_id):
    return f'{object_id} RETURNED TO DESIGNATED LOCATION'


def new_object(object_id):
    return f'NEW OBJECT DETECTED: {object_id}'


def people_changed(before, after):
    return f'PERSON COUNT CHANGED: {before} -> {after}'


def event(time, kind, message, data):
    return {'time': time, 'event': kind, 'message': message, 'data': data}


def roi(box):
    """object_monitor.make_roi with ROI_MARGIN = 100."""
    x1, y1, x2, y2 = box
    return [max(0, x1 - 100), max(0, y1 - 100), min(WIDTH, x2 + 100), min(HEIGHT, y2 + 100)]


def box_of(object_id):
    return (INVENTORY.get(object_id) or ARRIVALS[object_id])[1]


def type_of(object_id):
    return (INVENTORY.get(object_id) or ARRIVALS[object_id])[0]


# Reports exactly as object_monitor.py writes them. R3 has none: SAM3 finished
# but the object monitor did not, so its state still names R2 as the last run
# and R4 records R2, not R3, as previous_capture.
REPORTS = {
    R1: {'person_count': 0, 'previous_capture': BEFORE_DAY, 'changes': []},
    R2: {'person_count': 0, 'previous_capture': R1, 'changes': [
        event('2026-12-01T18:00:41.207114+00:00', 'object_missing', missing('chair_2'),
              {'object': 'chair_2', 'type': 'chair', 'roi': roi(box_of('chair_2'))})]},
    R4: {'person_count': 6, 'previous_capture': R2, 'changes': [
        event('2026-12-01T18:20:44.019552+00:00', 'person_count_changed', people_changed(0, 6),
              {'previous': 0, 'current': 6}),
        event('2026-12-01T18:20:44.102877+00:00', 'object_returned', returned('chair_2'), {'object': 'chair_2'}),
        *[event(f'2026-12-01T18:20:44.{310000 + i * 1371:06d}+00:00', 'new_object', new_object(o),
                {'object': o, 'type': type_of(o), 'box': box_of(o)}) for i, o in enumerate(ARRIVALS)]]},
}

# ------------------------------------------------------- answers to check
SAMPLE_REPORT = R4
RETURNED_OBJECT = 'chair_2'
NEW_OBJECT_COUNT = sum(c['event'] == 'new_object' for c in REPORTS[R4]['changes'])
CHANGE_COUNT = len(REPORTS[R4]['changes'])
PREVIOUS_CAPTURE = REPORTS[R4]['previous_capture']
REPORT_COUNT = len(REPORTS)
UNREPORTED_RUN = R3


def run_time(run_id):
    date, clock = run_id.split('_')[:2]
    return f"{date}T{clock.replace('-', ':')}.{run_id.split('_')[2]}-08:00"


def detections(run_id):
    """SAM3-style detections, numbered per prompt as sam3_process.py does."""
    found = []
    scene = SCENES[run_id]
    for index, box in enumerate(scene['people']):
        found.append(('person', index, PERSON_SCORES[index], box))
    for prompt in PROMPTS[1:]:
        boxes = [box_of(o) for o in scene['objects'] if type_of(o) == prompt]
        for index, box in enumerate(sorted(boxes)):
            score = 0.97 - 0.031 * ((index * 7 + len(prompt)) % 9)
            found.append((prompt, index, round(score, 6), box))
    return found


def manifest(run_id, root='/home/learner/Jarvis'):
    found = detections(run_id)
    clock = run_id.split('_')[1].split('-')
    return {
        'schema_version': 1,
        'run_id': run_id,
        'captured_at': run_time(run_id),
        'capture_timestamp_source': 'filename',
        'processed_at': f"2026-12-01T{int(clock[0]) + 8:02d}:{clock[1]}:{int(clock[2]) + 31:02d}.402118+00:00",
        'source_image': f'{root}/Footage/{run_id}.jpg',
        'saved_original': 'original.jpg',
        'resolution': 1008,
        'image_size': {'width': WIDTH, 'height': HEIGHT},
        'prompts': PROMPTS,
        'detection_count': len(found),
        'detections': [{'prompt': p, 'index': i, 'score': s, 'box': b,
                        'raw_mask': f'raw_masks/{p}_{i}.png', 'overlay': f'overlays/{p}_{i}.png'}
                       for p, i, s, b in found],
    }


def report(run_id):
    value = REPORTS[run_id]
    return {'person_count': value['person_count'], 'person_count_method': 'sam3_score_0.50_no_overlap_filter',
            'observed_at': run_time(run_id), 'current_capture': run_id,
            'previous_capture': value['previous_capture'], 'changes': value['changes']}


def object_state():
    objects = {}
    for object_id in list(INVENTORY) + list(ARRIVALS):
        box = box_of(object_id)
        objects[object_id] = {'type': type_of(object_id), 'roi': roi(box), 'last_box': box, 'last_score': 0.94,
                              'status': 'present', 'missing_count': 0, 'alerted': False}
    return {'initialized': True, 'last_run_id': R4, 'objects': objects, 'person_count': 6}


def event_log():
    lines = [event('2026-11-30T16:10:39.551020+00:00', 'inventory_initialized', 'Initial object inventory created.',
                   {'object_count': len(INVENTORY)})]
    for run_id in RUNS:
        lines += REPORTS.get(run_id, {}).get('changes', [])
    return ''.join(json.dumps(line) + '\n' for line in lines)


# ----------------------------------------------------------------- images
COLORS = {'person': (233, 120, 98), 'laptop': (102, 196, 255), 'phone': (255, 214, 102),
          'monitor': (160, 230, 140), 'chair': (199, 160, 255), 'mac mini': (255, 160, 200)}


def draw_scene(run_id):
    from PIL import Image, ImageDraw
    image = Image.new('RGB', (WIDTH, HEIGHT), (34, 40, 48))
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, WIDTH, 110], fill=(52, 60, 70))            # back wall
    draw.rectangle([24, 24, 150, 96], fill=(120, 160, 190))           # window
    draw.rectangle([40, 238, 600, 252], fill=(110, 86, 64))           # desk
    draw.rectangle([10, 156, 470, 166], fill=(96, 76, 58))            # back bench
    scene = SCENES[run_id]
    for object_id in scene['objects']:
        kind = type_of(object_id)
        x1, y1, x2, y2 = box_of(object_id)
        shade = {'laptop': (70, 74, 84), 'phone': (24, 24, 28), 'monitor': (20, 24, 30),
                 'chair': (60, 50, 90), 'mac mini': (180, 182, 188)}[kind]
        draw.rectangle([x1, y1, x2, y2], fill=shade, outline=(140, 146, 156))
    for x1, y1, x2, y2 in scene['people']:
        middle = (x1 + x2) // 2
        draw.ellipse([middle - 14, y1, middle + 14, y1 + 28], fill=(200, 160, 130))
        draw.rectangle([x1 + 6, y1 + 30, x2 - 6, y2], fill=(70, 110, 150))
    draw.rectangle([0, HEIGHT - 22, WIDTH, HEIGHT], fill=(0, 0, 0))
    draw.text((8, HEIGHT - 17), f'TRAINING SAMPLE - drawn, not a camera photo - {run_id}', fill=(255, 230, 150))
    return image


def save(image, path, kind):
    buffer = io.BytesIO()
    image.save(buffer, kind, **({'quality': 80} if kind == 'JPEG' else {'optimize': True}))
    path.write_bytes(buffer.getvalue())


def write_run(folder, run_id, root):
    from PIL import Image, ImageDraw
    (folder / 'raw_masks').mkdir(parents=True)
    (folder / 'overlays').mkdir()
    photo = draw_scene(run_id)
    save(photo, folder / 'original.jpg', 'JPEG')
    combined = photo.copy()
    combined_draw = ImageDraw.Draw(combined)
    for prompt, index, score, box in detections(run_id):
        color = COLORS[prompt]
        mask = Image.new('L', (WIDTH, HEIGHT), 0)
        ImageDraw.Draw(mask).rectangle(box, fill=255)
        save(mask, folder / 'raw_masks' / f'{prompt}_{index}.png', 'PNG')
        overlay = photo.copy()
        draw = ImageDraw.Draw(overlay)
        for target in (draw, combined_draw):
            target.rectangle(box, outline=color, width=3)
            target.text((box[0] + 4, max(2, box[1] - 14)), f'{prompt} {score:.2f}', fill=color)
        save(overlay, folder / 'overlays' / f'{prompt}_{index}.png', 'PNG')
    save(combined, folder / 'combined_overlay.png', 'PNG')
    (folder / 'manifest.json').write_text(json.dumps(manifest(run_id, root), indent=2) + '\n')
    if run_id in REPORTS:
        (folder / 'changes.json').write_text(json.dumps(report(run_id), indent=2) + '\n')


# --------------------------------------------------------- training files
README = """\
JARVIS LINUX LAB - TRAINING WORKSPACE

This is your own disposable copy of the Jarvis project for practice.
Nothing here is connected to the classroom computer, its camera, its
speakers, Spotify, or the real capture history.

* Source files (src/, bin/, Jarvis-Web/, systemd/) are copies of the current
  Jarvis code, taken when this workspace was made. Editing them changes only
  your copy.
* Masks/runs/ and Footage/ hold a constructed TRAINING SAMPLE in the real
  folder layout. They are drawn pictures, not classroom photos.
* labs/ holds training-only programs.
* src/jarvis/music/jarvis_spotify.py is a TRAINING ADAPTER: same commands as
  the real program, no audio, no Spotify.

Use "Reset workspace" on the training page to start over.
"""

MASKS_NOTE = """\
TRAINING SAMPLE. These run folders follow the real Masks/runs/<run id>/
layout written by src/jarvis/vision/sam3_process.py and
src/jarvis/vision/object_monitor.py, but the day, pictures and reports
were constructed for the Linux Lab. They are not classroom captures.
"""

STARTER = '''\
"""Lab 4 training script: summarize one Jarvis change report (changes.json).

Training copy only. It reads a sample report and changes nothing.
Run it from this folder (python3 report_summary.py), or from anywhere else
by giving its path (from the project folder: python3 labs/report_summary.py).
"""
import json
import os
import sys

# The report to read: the latest capture's changes.json, unless you name one.
# It is found from this file's folder, so it works wherever you run it from.
here = os.path.dirname(os.path.abspath(__file__))
path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "Masks", "latest", "changes.json")

with open(path) as report_file
    report = json.load(report_file)

changes = report["changes"]
print(len(changes), "events")
print("DEBUG: delete this line")

# TODO (Lab 4, step 2): print each event's message, one per line.
# Every event in changes looks like {"event": ..., "message": ..., ...}.
'''

WATCHER_SCRIPT = '''\
#!/usr/bin/env bash
# TRAINING WATCHER for the Linux Lab. It only imitates bin/run_sam.sh while that
# script waits for new photos. It never runs SAM3 or the object monitor, never
# reads a camera, and never writes a report.
echo "TRAINING WATCHER: waiting for new images in $HOME/Jarvis/Footage (training copy; SAM3 is not run)"
while true; do
    sleep 3600
done
'''

ADAPTER = '''\
#!/usr/bin/env python3
"""TRAINING ADAPTER for the Linux Lab, in place of the real jarvis_spotify.py.

It accepts the same commands as src/jarvis/music/jarvis_spotify.py
(authorize, status, play QUERY..., pause, resume, next, previous, now-playing)
and prints the same replies, but it plays no audio and never contacts Spotify.
It keeps a pretend player in ~/.lab/music.json, which the training page shows.
"""
import argparse
import json
from pathlib import Path
import sys

STATE = Path.home() / ".lab" / "music.json"
CATALOG = [
    {"name": "Neon Harbor", "artists": "Static Wave"},
    {"name": "Orbit Lines", "artists": "Glass Signal"},
    {"name": "Paper Satellites", "artists": "The Calibrators"},
]


def load():
    try:
        value = json.loads(STATE.read_text())
        if isinstance(value, dict):
            return value
    except (OSError, ValueError):
        pass
    return {"state": "stopped", "track": None, "log": []}


def save(value, command, result, ok):
    value["log"] = (value.get("log") or [])[-49:] + [{"command": command, "result": result, "ok": ok}]
    STATE.parent.mkdir(exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\\n")
    temporary.replace(STATE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    authorize_parser = subparsers.add_parser("authorize")
    authorize_parser.add_argument("--manual", action="store_true")
    subparsers.add_parser("status")
    play_parser = subparsers.add_parser("play")
    play_parser.add_argument("query", nargs="+")
    for name in ("pause", "resume", "next", "previous", "now-playing"):
        subparsers.add_parser(name)
    arguments = parser.parse_args()
    print("[training adapter: no audio, no Spotify]", file=sys.stderr)
    player = load()
    command, ok = arguments.command, True
    if command == "authorize":
        result = "Training adapter: no Spotify account is used here."
    elif command == "status":
        result = "Training adapter: no Spotify account is used here."
    elif command == "play":
        query = " ".join(arguments.query)
        track = next((t for t in CATALOG if t["name"].lower() in query.lower()), None)
        if track is None:
            result, ok = f"I could not find {query} on Spotify.", False
        else:
            player.update(state="playing", track=track)
            result = f"Playing {track['name']} by {track['artists']}."
        command = f"play {query}"
    elif command == "now-playing":
        track = player.get("track")
        if player.get("state") == "stopped" or not track:
            result = "Spotify is not playing anything right now."
        else:
            state = "paused on" if player.get("state") == "paused" else "playing"
            result = f"Spotify is {state} {track['name']} by {track['artists']}."
    else:
        result = {"pause": "Music paused.", "resume": "Resuming music.", "next": "Skipping to the next track.",
                  "previous": "Going back to the previous track."}[command]
        if command == "pause" and player.get("state") == "playing":
            player["state"] = "paused"
        elif command == "resume" and player.get("track"):
            player["state"] = "playing"
    save(player, command, result, ok)
    print(result, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
'''

BACKUP_NOTE = ('# OLD BACKUP COPY (training workspace). Jarvis no longer runs this file.\n'
               '# The current object monitor is src/jarvis/vision/object_monitor.py.\n')


# ------------------------------------------------------- facts for checks

def change_report_reads():
    """server.py lines that read a capture's changes.json."""
    lines = (REPO / 'Jarvis-Web/backend/server.py').read_text(encoding='utf-8').splitlines()
    return [n for n, line in enumerate(lines, 1) if 'changes.json' in line and re.search(r'read_text|saved_json', line)]


def latest_function():
    """The app.js function that requests /api/latest (the daily captures list)."""
    lines = (REPO / 'Jarvis-Web/frontend/app.js').read_text(encoding='utf-8').splitlines()
    where = next(n for n, line in enumerate(lines) if "'/api/latest" in line)
    for line in reversed(lines[:where + 1]):
        match = re.search(r'function\s+([A-Za-z_$][\w$]*)', line)
        if match:
            return match.group(1)
    raise LookupError('no function around /api/latest')


def version():
    """Changes whenever a copied source file or this builder changes."""
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for name in SOURCE_FILES + ['bin/' + n for n in LAUNCHERS]:
        path = REPO / name
        digest.update(name.encode() + b'\0' + (path.read_bytes() if path.is_file() else b''))
    return digest.hexdigest()[:16]


def build(home: Path, project: str, sandbox_root: str):
    """Write a fresh workspace.

    home is the learner's home on the server, project the Jarvis folder inside
    it, and sandbox_root the same folder as the learner sees it.
    """
    root = home / project
    root.mkdir(parents=True)
    for name in SOURCE_FILES:
        source = REPO / name
        if source.is_file():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    (root / 'bin').mkdir()
    for name in LAUNCHERS:
        shutil.copyfile(REPO / 'bin' / name, root / 'bin' / name)
        os.chmod(root / 'bin' / name, 0o755)
    (root / SPOTIFY).parent.mkdir(parents=True, exist_ok=True)
    (root / SPOTIFY).write_text(ADAPTER)
    (root / BACKUP).parent.mkdir(parents=True)
    (root / BACKUP).write_text(BACKUP_NOTE + (REPO / 'src/jarvis/vision/object_monitor.py').read_text(encoding='utf-8'))
    state = root / 'object_monitor' / 'object_monitor'
    state.mkdir(parents=True)
    (state / 'object_state.json').write_text(json.dumps(object_state(), indent=2) + '\n')
    (state / 'events.jsonl').write_text(event_log())
    (root / 'Footage').mkdir()
    runs = root / 'Masks' / 'runs'
    runs.mkdir(parents=True)
    (root / 'Masks' / 'README-TRAINING.txt').write_text(MASKS_NOTE)
    for run_id in RUNS:
        write_run(runs / run_id, run_id, sandbox_root)
        shutil.copyfile(runs / run_id / 'original.jpg', root / 'Footage' / f'{run_id}.jpg')
    os.symlink(f'runs/{R4}', root / 'Masks' / 'latest')
    (root / 'labs' / 'training-watcher').mkdir(parents=True)
    (root / SCRIPT).write_text(STARTER)
    (root / WATCHER).write_text(WATCHER_SCRIPT)
    os.chmod(root / WATCHER, 0o755)
    (root / 'TRAINING-README.txt').write_text(README)
    (home / '.lab').mkdir()
    (home / '.bash_history').write_text('')
