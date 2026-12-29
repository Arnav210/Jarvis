"""Turn person boxes from separate photos into anonymous room presence.

Pure Python: no camera, model, file, or identity data. A track is a place in the
room that stayed occupied, not a known person. See docs/PRESENCE.md.
"""
from dataclasses import dataclass
from datetime import datetime

# Starting values for photos ten minutes apart; not yet tuned on classroom photos.
MIN_MATCH_IOU = 0.3            # Overlap (0 to 1) needed to match a box to a track.
MAX_BRIDGED_MISSES = 1         # Missed captures in a row that do not end a stay.
MAX_BRIDGED_SECONDS = 25 * 60  # Longest gap to bridge, even if the camera was off.
MAX_RETURN_SECONDS = 45 * 60   # Longest absence before a return is a new track.
MIN_SIGHTINGS = 2              # A stay seen in fewer captures is a false detection.
MIN_PRESENT_SECONDS = 5 * 60   # Shortest first-to-last sighting that counts.


@dataclass(frozen=True)
class Capture:
    """One photo. Include photos with no people: an empty room is evidence too."""
    captured_at: datetime
    boxes: tuple = ()  # Person boxes as (x1, y1, x2, y2), already filtered by score.


@dataclass(frozen=True)
class Sighting:
    captured_at: datetime
    box: tuple


@dataclass(frozen=True)
class Interval:
    """A stay, from first to last sighting. The real times may be a capture wider."""
    start: datetime
    end: datetime
    sightings: int

    @property
    def seconds(self):
        return (self.end - self.start).total_seconds()


@dataclass(frozen=True)
class Track:
    track_id: int  # Numbered from 1 in each report; never an identity.
    sightings: tuple
    intervals: tuple


@dataclass(frozen=True)
class Headcount:
    captured_at: datetime
    detected: int  # Boxes in this capture.
    present: int   # Tracks whose stay covers this capture.


@dataclass(frozen=True)
class PresenceReport:
    tracks: tuple
    headcount: tuple


def box_iou(first, second):
    # object_monitor.py has the same formula, but importing it runs the monitor.
    width = max(0, min(first[2], second[2]) - max(first[0], second[0]))
    height = max(0, min(first[3], second[3]) - max(first[1], second[1]))
    shared = width * height
    areas = sum(max(0, box[2] - box[0]) * max(0, box[3] - box[1]) for box in (first, second))
    return shared / (areas - shared) if areas > shared else 0.0


def _ordered(captures):
    captures = list(captures)
    if any(capture.captured_at.utcoffset() is None for capture in captures):
        raise ValueError('Capture times must include a timezone')
    captures.sort(key=lambda capture: capture.captured_at)
    if any(a.captured_at == b.captured_at for a, b in zip(captures, captures[1:])):
        raise ValueError('Each capture time must appear only once')
    return captures


def _match(captures):
    """Return tracks as lists of (capture index, box), one box per track per capture."""
    tracks = []
    for index, capture in enumerate(captures):
        pairs = []
        for track_index, track in enumerate(tracks):
            last_index, last_box = track[-1]
            away = (capture.captured_at - captures[last_index].captured_at).total_seconds()
            if away > MAX_RETURN_SECONDS:
                continue
            for box_index, box in enumerate(capture.boxes):
                overlap = box_iou(last_box, box)
                if overlap >= MIN_MATCH_IOU:
                    # Tracks seen in the previous capture choose first, then best overlap.
                    pairs.append((last_index < index - 1, -overlap, track_index, box_index))
        used_tracks, used_boxes = set(), set()
        for _, _, track_index, box_index in sorted(pairs):
            if track_index not in used_tracks and box_index not in used_boxes:
                tracks[track_index].append((index, capture.boxes[box_index]))
                used_tracks.add(track_index)
                used_boxes.add(box_index)
        tracks.extend([(index, box)] for box_index, box in enumerate(capture.boxes)
                      if box_index not in used_boxes)
    return tracks


def _intervals(track, captures):
    """Bridge short gaps, split longer ones, and drop stays that are too weak."""
    stays = [[track[0][0]]]
    for (before, _), (after, _) in zip(track, track[1:]):
        gap = (captures[after].captured_at - captures[before].captured_at).total_seconds()
        if after - before - 1 > MAX_BRIDGED_MISSES or gap > MAX_BRIDGED_SECONDS:
            stays.append([])
        stays[-1].append(after)
    intervals = (Interval(captures[stay[0]].captured_at, captures[stay[-1]].captured_at, len(stay))
                 for stay in stays)
    return tuple(stay for stay in intervals
                 if stay.sightings >= MIN_SIGHTINGS and stay.seconds >= MIN_PRESENT_SECONDS)


def analyze_presence(captures):
    """Build tracks, stays, and a headcount timeline for one class period's captures."""
    captures = _ordered(captures)
    tracks = []
    for matched in _match(captures):
        intervals = _intervals(matched, captures)
        if intervals:
            sightings = tuple(Sighting(captures[index].captured_at, tuple(box)) for index, box in matched)
            tracks.append(Track(len(tracks) + 1, sightings, intervals))
    headcount = tuple(
        Headcount(capture.captured_at, len(capture.boxes),
                  sum(any(stay.start <= capture.captured_at <= stay.end for stay in track.intervals)
                      for track in tracks))
        for capture in captures)
    return PresenceReport(tuple(tracks), headcount)
