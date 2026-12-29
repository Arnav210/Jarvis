# Room presence

`src/jarvis/vision/presence.py` turns the person boxes from separate photos into
anonymous stays and a headcount for one class period. It is a pure-Python building
block: it reads no files, needs no camera or model, and **is not connected to the
capture pipeline or the website yet**.

## Use

Pass the photos from one class period, with person boxes already filtered by score:

```python
from datetime import datetime
from jarvis.vision.presence import Capture, analyze_presence

report = analyze_presence([
    Capture(datetime.fromisoformat('2026-11-02T09:50:00-08:00'), ((100, 200, 200, 400),)),
    Capture(datetime.fromisoformat('2026-11-02T10:00:00-08:00'), ((105, 200, 205, 400),)),
])
report.tracks[0].intervals   # one stay, 9:50 to 10:00
report.headcount[0].present  # 1
```

Include photos in which nobody was detected, or departures cannot be seen. Order does
not matter. Times need a timezone, and each time may appear only once.

| Result | Meaning |
| --- | --- |
| `tracks` | Places in the room that stayed occupied, each with its `sightings` and `intervals` (stays) |
| `headcount[].detected` | Boxes in that photo |
| `headcount[].present` | Tracks whose stay covers that photo, after smoothing |

## How it works

1. Match each box to the track it overlaps most. A box and a track match at most once per
   photo, and tracks seen in the previous photo choose first.
2. Bridge a single missed photo, unless the gap is too long to assume anything.
3. Split longer absences into separate stays.
4. Drop stays with too few sightings or too little time.

The thresholds are constants at the top of the module. They are starting values for the
current ten-minute photo schedule and have not been tuned on classroom photos.

## Limits

- **A track is a place, not a person.** If one person leaves and another takes the same
  seat, they can share a track. Someone who changes seats becomes a new track.
- Stay times are accurate only to the gap between photos, currently about ten minutes.
- Someone seen in only one photo is not counted, even if they were really there.
- A person whom SAM3 repeatedly detects twice is counted twice.
- Boxes are compared by position, so moving the camera breaks the matching.

## Privacy

The module uses no faces, names, or appearance. Track numbers restart in every report
and must not be linked to a student. Boxes show where someone sat, so keep them on the
Jarvis computer and share only counts and times.

## Tests

`tests/unit_presence.py` uses synthetic boxes and runs with `tools/run_checks.py`.
