"""Training captures for Jarvis onboarding.

Everything in this module is a clearly labeled TRAINING FIXTURE. These are drawn
schematic scenes, not photographs, and none of them is a live or saved Jarvis
observation. They never touch the camera, the capture archive, Masks/, or the
object monitor's inventory.

Categories match the SAM3 prompts in src/jarvis/vision/sam3_process.py, and the
event messages match the formats written by src/jarvis/vision/object_monitor.py.
Captures are numbered per picture ("chair 1") exactly like the dashboard's
object inspector.
"""
from __future__ import annotations

from html import escape

WIDTH, HEIGHT = 640, 480
FIXTURE_NOTICE = 'TRAINING SAMPLE · NOT A REAL CAPTURE'

# Stable spots in the drawn classroom. Boxes are [x1, y1, x2, y2] in pixels.
SPOT = {
    'left_laptop': [118, 254, 204, 300],
    'left_phone': [214, 288, 246, 300],
    'right_phone': [342, 288, 374, 300],
    'monitor': [420, 206, 502, 300],
    'mac_mini': [508, 284, 540, 300],
    'left_chair': [92, 318, 162, 420],
    'right_chair': [430, 318, 500, 420],
    'center_chair': [272, 318, 338, 420],
    'door_chair': [480, 352, 548, 452],
}


def item(category, spot, *, detected=True, score=0.9, position=''):
    box = SPOT[spot] if isinstance(spot, str) else spot
    return {'category': category, 'box': list(box), 'detected': detected,
            'score': score, 'position': position}


def person(box, position, score=0.93):
    return item('person', box, score=score, position=position)


def event(kind, message):
    return {'event': kind, 'message': message}


# The usual furniture. Positions are written for people using screen readers and
# are shown when a detection is selected, like the dashboard's object detail.
def base(*, laptop=True, center_chair=True, right_chair=True):
    objects = [
        item('monitor', 'monitor', score=0.97, position='On the right desk'),
        item('mac mini', 'mac_mini', score=0.88, position='Beside the monitor on the right desk'),
        item('chair', 'left_chair', score=0.92, position='At the left desk, below the window'),
    ]
    if right_chair:
        objects.append(item('chair', 'right_chair', score=0.9, position='At the right desk'))
    if center_chair:
        objects.append(item('chair', 'center_chair', score=0.89, position='In the middle of the room'))
    if laptop:
        objects.append(item('laptop', 'left_laptop', score=0.95, position='On the left desk, below the window'))
    return objects


CAPTURES = {
    # Every sequence below follows object_monitor.py: a tracked object becomes
    # MISSING only after two processed pictures in a row without it (alerted
    # once), RETURNED is logged only for an object that was missing, any
    # unmatched detection is registered as a NEW OBJECT with the next number,
    # and PERSON COUNT CHANGED compares with the previous processed picture.
    # Pictures follow jarvis-capture.timer: every ten minutes, 8:10 AM-3:40 PM.

    # Morning, 8:10-9:30 (Missions 3 and 4).
    'T-100': {'time': '8:10 AM', 'objects': base(), 'changes': [],
              'description': 'Training classroom at 8:10. A window on the left wall, a whiteboard, and a door on the right. A laptop on the left desk, a monitor and Mac mini on the right desk, and three empty chairs.'},
    'T-101': {'time': '8:20 AM', 'objects': base() + [item('phone', 'right_phone', score=0.81, position='On the right desk, left of the monitor')],
              'changes': [event('new_object', 'NEW OBJECT DETECTED: phone_1')],
              'description': 'Training classroom at 8:20. Same furniture as 8:10, plus a phone on the right desk.'},
    'T-102': {'time': '8:30 AM',
              'objects': base() + [item('phone', 'right_phone', score=0.84, position='On the right desk, left of the monitor'),
                                   item('phone', 'left_phone', score=0.78, position='On the left desk, below the window, right of the laptop')],
              'changes': [event('new_object', 'NEW OBJECT DETECTED: phone_2')],
              'description': 'Training classroom at 8:30. Two phones: one on each desk. The laptop is on the left desk, below the window.'},
    # 9:10 (not shown): a person arrives (0 -> 1) and hides the laptop for the first time.
    'T-104': {'time': '9:20 AM',
              'objects': base(laptop=False) + [item('laptop', 'left_laptop', detected=False),
                                               item('phone', 'right_phone', score=0.83, position='On the right desk, left of the monitor'),
                                               item('phone', 'left_phone', score=0.76, position='On the left desk, right of the laptop'),
                                               person([130, 150, 216, 452], 'Standing in front of the left desk, below the window')],
              'changes': [event('object_missing', 'LAPTOP_1 MISSING FROM DESIGNATED LOCATION')],
              'description': 'Training classroom at 9:20. A person stands in front of the left desk, covering most of it. Only a thin edge of the laptop is visible behind them. Jarvis did not detect the laptop here or at 9:10. Both phones are still on the desks.'},
    'T-106': {'time': '9:30 AM',
              'objects': base() + [item('phone', 'right_phone', score=0.84, position='On the right desk, left of the monitor'),
                                   item('phone', 'left_phone', score=0.77, position='On the left desk, below the window, right of the laptop')],
              'changes': [event('person_count_changed', 'PERSON COUNT CHANGED: 1 -> 0'),
                          event('object_returned', 'laptop_1 RETURNED TO DESIGNATED LOCATION')],
              'description': 'Training classroom at 9:30. The person has left. The laptop is visible again on the left desk, below the window.'},

    # Another day, 10:10-11:00 (Missions 1 and 5).
    'T-201': {'time': '10:10 AM', 'objects': base(), 'changes': None,
              'description': 'Training classroom at 10:10. This capture has not been analyzed for changes yet, so it has no people count either.'},
    'T-202': {'time': '10:20 AM', 'objects': base(right_chair=False), 'changes': [],
              'description': 'Training classroom at 10:20. The right desk has no chair. This is the first picture without it, so no change is recorded yet.'},
    'T-203': {'time': '10:30 AM',
              'objects': base(right_chair=False) + [person([86, 196, 170, 420], 'Sitting at the left desk'),
                                                    person([420, 196, 504, 420], 'Standing at the right desk'),
                                                    person([264, 190, 346, 420], 'Standing in the middle of the room')],
              'changes': [event('person_count_changed', 'PERSON COUNT CHANGED: 0 -> 3'),
                          event('object_missing', 'CHAIR_2 MISSING FROM DESIGNATED LOCATION')],
              'description': 'Training classroom at 10:30. Three people: one sitting at the left desk, one standing at the right desk, and one in the middle of the room. The right desk still has no chair.'},
    'T-204': {'time': '10:40 AM',
              'objects': base(right_chair=False) + [person([86, 196, 170, 420], 'Sitting at the left desk'),
                                                    person([420, 196, 504, 420], 'Standing at the right desk'),
                                                    person([264, 190, 346, 420], 'Standing in the middle of the room')],
              'changes': [],
              'description': 'Training classroom at 10:40. The same three people. The right desk has no chair, but no new change is recorded because it was already reported missing at 10:30.'},
    'T-205': {'time': '10:50 AM', 'objects': base(),
              'changes': [event('person_count_changed', 'PERSON COUNT CHANGED: 3 -> 0'),
                          event('object_returned', 'chair_2 RETURNED TO DESIGNATED LOCATION')],
              'description': 'Training classroom at 10:50. Everyone has left and the chair is back at the right desk.'},
    'T-206': {'time': '11:00 AM', 'objects': base() + [item('phone', 'right_phone', score=0.8, position='On the right desk, left of the monitor')],
              'changes': [event('new_object', 'NEW OBJECT DETECTED: phone_1')],
              'description': 'Training classroom at 11:00. A phone is on the right desk.'},

    # Afternoon, 1:10-1:50 (final mission). Chair numbers in a picture are per
    # picture, not tracker ids.
    'T-301': {'time': '1:10 PM', 'objects': base(), 'changes': [],
              'description': 'Training classroom at 1:10. Chairs at the left desk, the right desk, and in the middle of the room.'},
    'T-302': {'time': '1:20 PM', 'objects': base() + [person([264, 190, 346, 420], 'Standing in the middle of the room')],
              'changes': [event('person_count_changed', 'PERSON COUNT CHANGED: 0 -> 1')],
              'description': 'Training classroom at 1:20. One person stands in the middle of the room, next to the middle chair.'},
    'T-303': {'time': '1:30 PM',
              'objects': [item('chair', 'door_chair', score=0.86, position='Beside the door')] + base(center_chair=False),
              'changes': [event('person_count_changed', 'PERSON COUNT CHANGED: 1 -> 0'),
                          event('new_object', 'NEW OBJECT DETECTED: chair_4')],
              'description': 'Training classroom at 1:30. A chair now stands beside the door. The middle of the room is empty.'},
    'T-304': {'time': '1:40 PM',
              'objects': [item('chair', 'door_chair', score=0.87, position='Beside the door')] + base(center_chair=False),
              'changes': [event('object_missing', 'CHAIR_3 MISSING FROM DESIGNATED LOCATION')],
              'description': 'Training classroom at 1:40. Chairs at the left desk and the right desk, and a third chair beside the door. The middle of the room is empty.'},
    'T-305': {'time': '1:50 PM',
              'objects': [item('chair', 'door_chair', score=0.85, position='Beside the door')] + base(center_chair=False),
              'changes': None,
              'description': 'Training classroom at 1:50. This capture has not been analyzed for changes yet.'},
}

# Each archive task shows one training day, like the dashboard's Daily captures.
SETS = {
    'lesson-images': ['T-100', 'T-101', 'T-102'],
    'lesson-filter': ['T-201', 'T-202', 'T-203', 'T-204', 'T-205', 'T-206'],
    'final': ['T-301', 'T-302', 'T-303', 'T-304', 'T-305'],
}


def detections(capture_id):
    """Public detections, numbered per category in this picture."""
    counters, result = {}, []
    for ordinal, value in enumerate(CAPTURES[capture_id]['objects']):
        if not value['detected']:
            continue
        counters[value['category']] = counters.get(value['category'], 0) + 1
        result.append({'id': ordinal, 'category': value['category'],
                       'number': counters[value['category']], 'score': value['score'],
                       'box': value['box'], 'position': value['position']})
    return result


def detection_by_label(capture_id, label):
    """Find a detection by its inspector label, for example 'phone 2'."""
    return next((d for d in detections(capture_id) if f"{d['category']} {d['number']}" == label), None)


def summary(changes):
    """The dashboard's own wording (app.js): no report, no changes, or a count."""
    if changes is None:
        return 'Not analyzed'
    if not changes:
        return 'No confirmed changes'
    return f"{len(changes)} recorded {'change' if len(changes) == 1 else 'changes'} · inspect frame"


def people(capture_id):
    """The people count Jarvis saved for a capture, or None if it was not analyzed.

    Like /api/occupancy, only analyzed captures produce a point on the graph.
    """
    capture = CAPTURES[capture_id]
    if capture['changes'] is None:
        return None
    return sum(o['category'] == 'person' and o['detected'] for o in capture['objects'])


def card(capture_id):
    capture = CAPTURES[capture_id]
    return {'id': capture_id, 'time': capture['time'], 'summary': summary(capture['changes']),
            'has_changes': has_changes(capture_id), 'analyzed': capture['changes'] is not None}


def public_capture(capture_id, *, with_changes=True):
    """Capture details for the browser.

    Comparison activities ask what changed, so they omit the recorded events
    (the answer) until the activity is complete.
    """
    capture = CAPTURES[capture_id]
    value = {'id': capture_id, 'time': capture['time'], 'description': capture['description'],
             'detections': detections(capture_id), 'width': WIDTH, 'height': HEIGHT, 'training_fixture': True}
    if with_changes:
        value.update(card(capture_id))
        value['changes'] = None if capture['changes'] is None else [dict(c) for c in capture['changes']]
    return value


def has_changes(capture_id):
    """The dashboard filter keeps captures whose change list is a non-empty array."""
    changes = CAPTURES[capture_id]['changes']
    return isinstance(changes, list) and len(changes) > 0


def hit(capture_id, x, y):
    """Mirror the dashboard: the smallest detected region at the point wins."""
    hits = [d for d in detections(capture_id)
            if d['box'][0] <= x <= d['box'][2] and d['box'][1] <= y <= d['box'][3]]
    hits.sort(key=lambda d: ((d['box'][2] - d['box'][0]) * (d['box'][3] - d['box'][1]), -d['score'], d['id']))
    return hits[0] if hits else None


# ---------------------------------------------------------------- SVG drawing

PALETTE = ['#ff5050', '#50c8ff', '#78ff78', '#ffc850', '#c878ff', '#ff78c8']
CATEGORY_ORDER = ['person', 'laptop', 'phone', 'monitor', 'chair', 'mac mini']


def _rect(x, y, w, h, fill, rx=0, extra=''):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}"{extra}/>'


def _draw(value):
    x1, y1, x2, y2 = value['box']
    w, h = x2 - x1, y2 - y1
    kind = value['category']
    if kind == 'chair':
        return (_rect(x1 + 6, y1, w - 12, h * .42, '#3b5068', 4) + _rect(x1, y1 + h * .46, w, h * .14, '#4a6380', 3)
                + _rect(x1 + 4, y1 + h * .6, 5, h * .4, '#2c3d50') + _rect(x2 - 9, y1 + h * .6, 5, h * .4, '#2c3d50'))
    if kind == 'laptop':
        return (_rect(x1 + 6, y1, w - 12, h * .78, '#9fb3c8', 3) + _rect(x1 + 10, y1 + 4, w - 20, h * .78 - 8, '#22374d', 2)
                + _rect(x1, y1 + h * .78, w, h * .22, '#c3d1de', 2))
    if kind == 'phone':
        return _rect(x1, y1, w, h, '#0e151d', 2, ' stroke="#7f93a8" stroke-width="1"')
    if kind == 'monitor':
        return (_rect(x1, y1, w, h * .72, '#0f1924', 3, ' stroke="#8aa0b6" stroke-width="2"')
                + _rect(x1 + w / 2 - 5, y1 + h * .72, 10, h * .2, '#8aa0b6') + _rect(x1 + w / 2 - 18, y2 - 6, 36, 6, '#8aa0b6', 2))
    if kind == 'mac mini':
        return _rect(x1, y1, w, h, '#c9d3dc', 3)
    if kind == 'person':
        r = min(w, h) * .2
        return (f'<circle cx="{x1 + w / 2}" cy="{y1 + r}" r="{r}" fill="#d9b48f"/>'
                + _rect(x1, y1 + r * 2 + 4, w, h - r * 2 - 4, '#5d7a52', w * .3))
    return ''


def render_svg(capture_id, view='original', highlight=None):
    """Draw a labeled training scene. view is 'original' or 'overlay'."""
    capture = CAPTURES[capture_id]
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" width="{WIDTH}" height="{HEIGHT}" role="img">',
             f'<title>{escape(capture_id)} training capture, {escape(capture["time"])}</title>',
             _rect(0, 0, WIDTH, 330, '#1b2633'), _rect(0, 330, WIDTH, 150, '#131b25'),
             # Window, whiteboard, door, desks.
             _rect(40, 50, 160, 140, '#2b4a63', 2, ' stroke="#6d8ba3" stroke-width="4"'),
             _rect(118, 50, 4, 140, '#6d8ba3'), _rect(40, 118, 160, 4, '#6d8ba3'),
             _rect(250, 60, 220, 90, '#d7dee5', 2, ' stroke="#8b98a5" stroke-width="3"'),
             _rect(566, 120, 58, 210, '#4c3b2c', 2), f'<circle cx="576" cy="230" r="4" fill="#c9a86a"/>',
             _rect(40, 300, 290, 14, '#6b5743', 2), _rect(48, 314, 8, 86, '#54442f'), _rect(314, 314, 8, 86, '#54442f'),
             _rect(330, 300, 220, 14, '#6b5743', 2), _rect(338, 314, 8, 86, '#54442f'), _rect(534, 314, 8, 86, '#54442f')]
    # Draw the furniture first so people stand in front of it.
    for value in sorted(capture['objects'], key=lambda v: v['category'] == 'person'):
        parts.append(_draw(value))
    chosen = next((d for d in detections(capture_id) if d['id'] == highlight), None) if highlight is not None else None
    if chosen:
        # Like server.py highlight_detection(): the photo dimmed 63% toward black
        # except the selected object, which gets a 10% warm tint, a thin contour,
        # and its label. No other detections are drawn.
        x1, y1, x2, y2 = chosen['box']
        parts.append(f'<path d="M0 0H{WIDTH}V{HEIGHT}H0Z M{x1} {y1}V{y2}H{x2}V{y1}Z" fill="#000" fill-opacity="0.63" fill-rule="evenodd"/>')
        parts.append(_rect(x1, y1, x2 - x1, y2 - y1, '#c7b48b', 0, ' fill-opacity="0.10" stroke="#ebd8ae" stroke-width="1"'))
        parts.append(f'<text x="{x1 + 3}" y="{max(14, y1 - 5)}" font-family="Segoe UI, Arial, sans-serif" font-size="13" '
                     f'fill="#ffefce" stroke="#000" stroke-width="3" paint-order="stroke">'
                     f"{escape(chosen['category'] + ' ' + str(chosen['number']))}</text>")
    elif view == 'overlay':
        for value in detections(capture_id):
            color = PALETTE[(CATEGORY_ORDER.index(value['category']) * 7 + value['number'] - 1) % len(PALETTE)]
            x1, y1, x2, y2 = value['box']
            parts.append(_rect(x1, y1, x2 - x1, y2 - y1, color, 2,
                               f' fill-opacity="0.22" stroke="{color}" stroke-width="1.5"'))
            label = f"{value['category']} {value['number']}"
            parts.append(f'<text x="{x1 + 3}" y="{max(14, y1 - 5)}" font-family="Segoe UI, Arial, sans-serif" font-size="13" '
                         f'fill="{color}" stroke="#000" stroke-width="3" paint-order="stroke">{escape(label)}</text>')
    parts.append(_rect(0, 0, WIDTH, 26, '#0b111bdd'))
    parts.append(f'<text x="10" y="18" font-family="Segoe UI, Arial, sans-serif" font-size="13" fill="#f3ca8b">'
                 f'{FIXTURE_NOTICE} · {escape(capture_id)} · {escape(capture["time"])}</text>')
    parts.append('</svg>')
    return ''.join(parts)
