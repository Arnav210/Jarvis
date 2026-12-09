"""Declarative Jarvis onboarding journey: six missions of small activities.

Content editors change this file; the API and validators read it. Mission and
activity ids are stable identifiers stored in progress records, so rename them
only with a progress migration. Keys in PRIVATE_KEYS stay on the server: answer
keys, accepted targets, expected commands, required sandbox states, feedback,
and hints (hints are released one at a time on request).

Each activity shows one short goal, one instruction, and one interaction.
Longer explanations live in the hints, which never complete an activity.

Activity kinds
  pick     click the right control in a sample dashboard   private: accept, feedback
  command  type commands into a simulated console          private: steps
  archive  open, view, select, or filter sample captures,  private: expect, answers, feedback
           optionally followed by questions
  compare  compare two sample captures, then answer        private: answers, feedback
"""
from __future__ import annotations

import onboarding_fixtures as fixtures

# Training songs are fictional so a correct answer can never be mistaken for a
# real playback request. Their titles avoid router trigger words (next, last,
# music, skip, log, ...), which the tests verify against the real router.
SONGS = {
    'practice': {'title': 'Neon Harbor', 'artist': 'Static Wave'},
    'challenge': {'title': 'Orbit Lines', 'artist': 'Glass Signal'},
    'final': {'title': 'Paper Satellites', 'artist': 'The Calibrators'},
}

EVENT_OPTIONS = [
    {'id': 'new_object', 'label': 'New object'},
    {'id': 'object_missing', 'label': 'Object missing'},
    {'id': 'object_returned', 'label': 'Object returned'},
    {'id': 'none', 'label': 'No change'},
]

# Sample dashboard for Mission 1: one training day, drawn the way the real
# dashboard draws it. Each graph bar is one analyzed photo and opens that photo;
# a photo that was not analyzed leaves a blank slot (no people count), and
# Daily captures lists the newest first.
PREVIEW_DAY = ['T-201', 'T-202', 'T-203', 'T-204', 'T-205', 'T-206']


def preview_bar(capture_id):
    clock = fixtures.CAPTURES[capture_id]['time'].split()[0]
    count = fixtures.people(capture_id)
    bar = {'time': clock, 'people': count, 'capture': capture_id}
    if count is not None:
        bar['id'] = 'bar-' + clock.replace(':', '').zfill(4)
    return bar


PREVIEW = {
    'bars': [preview_bar(c) for c in PREVIEW_DAY],
    'captures': list(reversed(PREVIEW_DAY)),
}

MISSIONS = [
    {
        'id': 'explore',
        'title': 'Explore Jarvis',
        'summary': 'Tell what Jarvis shows now from what it saved earlier.',
        'tasks': [
            {
                'id': 'explore.live', 'kind': 'pick', 'title': 'Right now',
                'goal': 'The live view shows the room at this moment.',
                'instruction': 'Someone asks: is the projector on right now? Open the view that answers it.',
                'preview': PREVIEW,
                'accept': ['nav-live', 'live-start'],
                'feedback': {
                    'bar-': 'That bar is a saved photo from {time}. “Right now” needs the live view.',
                    'capture-': 'That is a saved capture from earlier. “Right now” needs the live view.',
                    'nav-overview': 'Overview shows saved counts, not the room right now.',
                    'nav-health': 'Capture health shows the photo schedule, not the room.',
                    'nav-archive': 'The archive holds saved photos. Look for the live camera.',
                },
                'hints': ['On school days Jarvis saves a photo every 10 minutes from 8:10 AM to 3:40 PM, so saved photos can be up to 10 minutes old.',
                          'Look for “Live” in the dashboard.'],
            },
            {
                'id': 'explore.saved', 'kind': 'pick', 'title': 'Earlier today',
                'goal': 'Each bar on the people graph is one analyzed photo. Selecting a bar opens that photo.',
                'instruction': 'How many people were in the room at 10:30? Open that photo from the people graph.',
                'preview': PREVIEW,
                'accept': ['bar-1030'],
                'feedback': {
                    'bar-': 'That bar is {time}. Find 10:30.',
                    'nav-live': 'The live view shows only this moment. It can’t go back to 10:30.',
                    'live-start': 'The live view shows only this moment. It can’t go back to 10:30.',
                    'capture-T-203': 'That is the 10:30 photo, but the count is on the people graph. Select its bar there.',
                    'capture-': 'That capture is from {time}. Select the 10:30 bar on the people graph.',
                    'nav-': 'The people graph is already on this page.',
                },
                'hints': ['Bars are in time order, left to right, one every 10 minutes.',
                          'A blank slot means that photo has no people count yet, not zero people.'],
            },
        ],
    },
    {
        'id': 'music',
        'title': 'Control music',
        'summary': 'Ask for a song and stop it with commands Jarvis understands.',
        'tasks': [
            {
                'id': 'music.play', 'kind': 'command', 'title': 'Request a song',
                'goal': 'Jarvis plays a song when you say “play” and its title.',
                'instruction': 'Ask Jarvis to play “Neon Harbor” by Static Wave.',
                'song': SONGS['practice'],
                'step_labels': ['Play Neon Harbor'],
                'steps': [{'intent': 'spotify_play', 'song': SONGS['practice']}],
                'hints': ['Start with the word “play”.',
                          'Put the title right after “play”. Adding “by Static Wave” is optional.',
                          'Stop after the title or artist: extra words become part of the Spotify search.'],
            },
            {
                'id': 'music.stop', 'kind': 'command', 'title': 'Play, then stop',
                'goal': 'To stop the music, name what to stop: the music, the song, or Spotify.',
                'instruction': 'Play “Orbit Lines” by Glass Signal, then stop it.',
                'song': SONGS['challenge'],
                'step_labels': ['Play Orbit Lines', 'Stop the music'],
                'steps': [{'intent': 'spotify_play', 'song': SONGS['challenge']}, {'intent': 'spotify_pause'}],
                'hints': ['One command at a time: first the request, then the stop.',
                          '“Jarvis stop” only cancels Jarvis’s reply. Say what to stop.',
                          'Stop the music, pause the music, stop the song, and stop Spotify all work.'],
            },
        ],
    },
    {
        'id': 'images',
        'title': 'Inspect an image',
        'summary': 'Open a saved capture, show its detections, and pick out one object.',
        'tasks': [
            {
                'id': 'images.overlay', 'kind': 'archive', 'title': 'Show the detections',
                'goal': 'The detection overlay outlines and labels every object Jarvis found.',
                'instruction': 'Open the 8:20 AM capture and switch to Detection overlay.',
                'set': 'lesson-images', 'tools': [],
                'expect': {'capture': 'T-101', 'view': 'overlay'},
                'hints': ['Daily captures lists the newest first.',
                          'The Photo / Detection overlay switch is above the picture.',
                          'You open older captures on the website. By voice, Jarvis can only open the latest image or the latest masked image, on the Jarvis computer.'],
            },
            {
                'id': 'images.select', 'kind': 'archive', 'title': 'Pick out an object',
                'goal': 'Detection numbers only count objects in one picture; they don’t say where an object is.',
                'instruction': 'In the 8:30 AM capture, select the phone below the window. Click it in the picture or use the object list.',
                'set': 'lesson-images', 'tools': [],
                'expect': {'capture': 'T-102', 'detection': 'phone 2'},
                'hints': ['The window is on the left wall.',
                          'There are two phones. Selecting one shows where it is.'],
            },
        ],
    },
    {
        'id': 'changes',
        'title': 'Understand object changes',
        'summary': 'Compare two captures and decide what really changed.',
        'tasks': [
            {
                'id': 'changes.new', 'kind': 'compare', 'title': 'Something appeared',
                'goal': 'Jarvis compares each capture with the objects it already tracks.',
                'instruction': 'Compare 8:10 with 8:20. What would Jarvis record?',
                'before': 'T-100', 'after': 'T-101',
                'fields': [{'id': 'event', 'label': 'Event', 'options': EVENT_OPTIONS}],
                'answers': {'event': 'new_object'},
                'feedback': {'event': {
                    'object_missing': 'Nothing that was there at 8:10 is gone at 8:20.',
                    'object_returned': 'A return needs an object that was missing before.',
                    'none': 'Look at the right desk.'}},
                'hints': ['Switch between Before and After and watch the desks.',
                          'Something is on the right desk at 8:20 that wasn’t there at 8:10.'],
            },
            {
                'id': 'changes.hidden', 'kind': 'compare', 'title': 'Hidden, not gone',
                'goal': '“Missing” means Jarvis didn’t detect an object in its spot in two pictures in a row.',
                'instruction': 'Compare 8:30 with 9:20. Jarvis missed the laptop at 9:10 and 9:20. Is it gone?',
                'before': 'T-102', 'after': 'T-104',
                'fields': [{'id': 'conclusion', 'label': 'What should you conclude?', 'options': [
                    {'id': 'blocked', 'label': 'Not necessarily: a person is hiding it'},
                    {'id': 'gone', 'label': 'Yes: the laptop left the room'},
                    {'id': 'broken', 'label': 'The camera stopped working'}]}],
                'answers': {'conclusion': 'blocked'},
                'feedback': {'conclusion': {
                    'gone': 'Look at the left desk behind the person. “Not detected” isn’t proof it was removed.',
                    'broken': 'The camera took this picture, so it is working.'}},
                'hints': ['Switch to Detection overlay and compare the left desk.',
                          'A person, a bag, or a coat can hide an object from the detector.'],
            },
            {
                'id': 'changes.returned', 'kind': 'compare', 'title': 'Back in place',
                'goal': 'When a missing object is detected in its spot again, Jarvis reports it returned.',
                'instruction': 'Compare 9:20 with 9:30. What would Jarvis record for the laptop?',
                'before': 'T-104', 'after': 'T-106',
                'fields': [{'id': 'event', 'label': 'Event', 'options': EVENT_OPTIONS}],
                'answers': {'event': 'object_returned'},
                'feedback': {'event': {
                    'new_object': 'Jarvis already tracks this laptop, so it isn’t new.',
                    'object_missing': 'The laptop is visible again at 9:30.',
                    'none': 'Jarvis reported the laptop missing at 9:20. What changed for it at 9:30?'}},
                'hints': ['At 9:20 the laptop was reported missing.',
                          'Now it is detected in its own spot again.'],
            },
        ],
    },
    {
        'id': 'evidence',
        'title': 'Find useful evidence',
        'summary': 'Filter a day of captures down to the ones with changes.',
        'tasks': [
            {
                'id': 'evidence.filter', 'kind': 'archive', 'title': 'Filter the day',
                'goal': 'The changes-only filter hides captures without recorded changes. It deletes nothing.',
                'instruction': 'Turn on “Captures with changes only”.',
                'set': 'lesson-filter', 'tools': ['filter', 'events'],
                'expect': {'filter': True},
                'hints': ['The filter is the checkbox in Daily captures, above the list.'],
            },
            {
                'id': 'evidence.returned', 'kind': 'archive', 'title': 'Find the return',
                'goal': 'Each capture lists the changes Jarvis recorded in it.',
                'instruction': 'With the filter on, find the capture where an object came back. Which object was it?',
                'set': 'lesson-filter', 'tools': ['filter', 'events'],
                'expect': {'filter': True, 'capture': 'T-205'},
                'fields': [{'id': 'object', 'label': 'Object', 'options': [
                    {'id': 'chair_2', 'label': 'chair_2'}, {'id': 'laptop_1', 'label': 'laptop_1'},
                    {'id': 'phone_1', 'label': 'phone_1'}]}],
                'answers': {'object': 'chair_2'},
                'feedback': {'object': {
                    'laptop_1': 'Read the change in the capture you opened.',
                    'phone_1': 'phone_1 is a new object at 11:00, not a return.'}},
                'hints': ['Open each listed capture and read its changes.', 'Look for the word RETURNED.'],
            },
            {
                'id': 'evidence.unknown', 'kind': 'archive', 'title': 'No report yet',
                'goal': '“Not analyzed” means there is no change report, so nobody knows yet.',
                'instruction': 'Turn the filter off and open 10:10. What does Jarvis know about changes there?',
                'set': 'lesson-filter', 'tools': ['filter', 'events'],
                'expect': {'filter': False, 'capture': 'T-201'},
                'fields': [{'id': 'known', 'label': 'At 10:10, Jarvis…', 'options': [
                    {'id': 'unknown', 'label': 'Has no report yet, so changes are unknown'},
                    {'id': 'nothing', 'label': 'Found that nothing changed'},
                    {'id': 'deleted', 'label': 'Deleted the capture'}]}],
                'answers': {'known': 'unknown'},
                'feedback': {'known': {
                    'nothing': 'That would read “No confirmed changes”, like 10:20.',
                    'deleted': 'The capture is still in the list. Filters never delete captures.'}},
                'hints': ['Compare the labels under 10:10 and 10:20.'],
            },
        ],
    },
    {
        'id': 'final',
        'title': 'Final challenge',
        'final': True,
        'summary': 'Use everything together on a new afternoon.',
        'tasks': [
            {
                'id': 'final.music', 'kind': 'command', 'title': 'Quiet down',
                'goal': 'A classmate wants music during work time.',
                'instruction': 'Play “Paper Satellites” by The Calibrators. When work time ends, stop it.',
                'song': SONGS['final'],
                'step_labels': ['Play the song', 'Stop it'],
                'steps': [{'intent': 'spotify_play', 'song': SONGS['final']}, {'intent': 'spotify_pause'}],
                'hints': ['Review Control music.'],
            },
            {
                'id': 'final.inspect', 'kind': 'archive', 'title': 'Find the evidence',
                'goal': 'Jarvis reported CHAIR_3 missing this afternoon.',
                'instruction': 'Find that capture, show its detections, and select the chair that is out of place.',
                'set': 'final', 'tools': ['filter', 'events'],
                'expect': {'capture': 'T-304', 'view': 'overlay', 'detection': 'chair 1'},
                'hints': ['Review Find useful evidence.',
                          'Compare with 1:10 to see where the chairs usually stand.'],
            },
            {
                'id': 'final.explain', 'kind': 'archive', 'title': 'Explain it',
                'goal': 'Read every change from this afternoon, not just the alarming one.',
                'instruction': 'What most likely happened to chair_3?',
                'set': 'final', 'tools': ['filter', 'events'],
                'expect': {},
                'fields': [{'id': 'happened', 'label': 'chair_3…', 'options': [
                    {'id': 'moved', 'label': 'Was moved beside the door'},
                    {'id': 'removed', 'label': 'Was taken out of the room'},
                    {'id': 'extra', 'label': 'Has a new fourth chair next to it'}]}],
                'answers': {'happened': 'moved'},
                'feedback': {'happened': {
                    'removed': 'Count the chairs at 1:40 before deciding one left.',
                    'extra': 'Compare the number of chairs with 1:10.'}},
                'hints': ['Review Understand object changes.', 'Read the 1:30 change.'],
            },
        ],
    },
]

PUBLIC_TASK_KEYS = ('id', 'kind', 'title', 'goal', 'instruction', 'fields', 'set', 'tools',
                    'song', 'step_labels', 'before', 'after')
PRIVATE_KEYS = ('answers', 'feedback', 'steps', 'expect', 'accept', 'hints')

TASKS = {task['id']: (mission, task) for mission in MISSIONS for task in mission['tasks']}
REQUIRED_TASKS = [task['id'] for mission in MISSIONS for task in mission['tasks']]


def public_task(task):
    value = {key: task[key] for key in PUBLIC_TASK_KEYS if key in task}
    value['hint_total'] = len(task.get('hints', []))
    if task['kind'] == 'command':
        value['step_total'] = len(task['steps'])
    if task['kind'] == 'pick':
        value['preview'] = task['preview']
    return value


def pick_targets(task):
    """Every control in the sample dashboard a learner may click."""
    preview = task['preview']
    return ({'nav-overview', 'nav-health', 'nav-live', 'nav-archive', 'live-start'}
            | {bar['id'] for bar in preview['bars'] if 'id' in bar}
            | {'capture-' + c for c in preview['captures']})


def validate_catalog():
    """Fail fast on authoring mistakes. Called at import and by tests."""
    from onboarding_fixtures import CAPTURES, SETS, detection_by_label
    seen = set()
    for mission in MISSIONS:
        assert mission['id'] not in seen and mission['summary'] and mission['tasks'], mission['id']
        seen.add(mission['id'])
        for task in mission['tasks']:
            assert task['id'].startswith(mission['id'] + '.'), task['id']
            assert task['kind'] in {'pick', 'command', 'archive', 'compare'}, task['id']
            assert task['goal'] and task['instruction'] and task.get('hints'), task['id']
            for field in task.get('fields', []):
                assert task['answers'][field['id']] in {o['id'] for o in field['options']}, task['id']
            if task['kind'] == 'pick':
                assert set(task['accept']) <= pick_targets(task), task['id']
            if task['kind'] == 'command':
                assert len(task['step_labels']) == len(task['steps']), task['id']
            if task['kind'] == 'compare':
                assert task['before'] in CAPTURES and task['after'] in CAPTURES and task['fields'], task['id']
            if task['kind'] == 'archive':
                assert task['set'] in SETS, task['id']
                expect = task['expect']
                if 'capture' in expect:
                    assert expect['capture'] in SETS[task['set']], task['id']
                if 'detection' in expect:
                    assert detection_by_label(expect['capture'], expect['detection']), task['id']
    for capture in PREVIEW['captures']:
        assert capture in CAPTURES, capture
    assert MISSIONS[-1].get('final'), 'The final challenge must be last'
