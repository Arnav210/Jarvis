"""Declarative Jarvis onboarding missions.

Content editors change this file; the API and validators read it. Mission and
task ids are stable identifiers stored in learner progress, so rename them only
with a progress migration. Everything under a task's PRIVATE_KEYS stays on the
server: answer keys, expected commands, and required sandbox states.

Task kinds
  form     one or more multiple-choice questions          private: answers, feedback
  command  typed commands checked in order                 private: steps
  archive  actions in the training capture archive,        private: expect, answers
           optionally followed by questions
"""
from __future__ import annotations

# Training songs are fictional so a correct answer can never be mistaken for a
# real playback request. Their titles avoid router trigger words (next, last,
# music, skip, log, ...), which the tests verify against the real router.
SONGS = {
    'example': {'title': 'Signal Bloom', 'artist': 'The Examples'},
    'practice': {'title': 'Neon Harbor', 'artist': 'Static Wave'},
    'challenge': {'title': 'Orbit Lines', 'artist': 'Glass Signal'},
    'final': {'title': 'Paper Satellites', 'artist': 'The Calibrators'},
}

EVENT_TYPE_OPTIONS = [
    {'id': 'new_object', 'label': 'New object'},
    {'id': 'object_missing', 'label': 'Object missing'},
    {'id': 'object_returned', 'label': 'Object returned'},
    {'id': 'person_count_changed', 'label': 'People changed'},
]

MISSIONS = [
    {
        'id': 'meet-jarvis',
        'title': 'Meet Jarvis',
        'objective': 'Tell the difference between what Jarvis shows live and what it has saved.',
        'explanation': [
            'Jarvis is this room’s local voice and vision assistant. Say “Hey Jarvis”, wait for it to listen, then say one command: play music, ask about the room, hear the mission briefing, and more.',
            'The Jarvis website shows two different kinds of information:',
            {'list': [
                'Live view: camera video right now. It is not recorded and not analyzed.',
                'Saved observations: photos taken every 10 minutes on weekdays (8:10 AM–3:40 PM) and analyzed for people and objects. The people graph, capture archive, detections, and change events all come from these saved photos, so they can be several minutes old.',
            ]},
        ],
        'example': {'title': 'Worked example', 'kind': 'steps', 'lines': [
            'Question: “How many people were here at 9:10?”',
            'Feature: saved observations. Select the 9:10 bar on the people graph, then open its photo.',
            'Why not live view? It only shows the room now and keeps no history.',
        ]},
        'tasks': [
            {
                'id': 'meet-jarvis.practice', 'stage': 'practice', 'kind': 'form',
                'title': 'Sort the requests',
                'prompt': 'Choose the feature that answers each request.',
                'fields': [
                    {'id': 'projector', 'label': 'Is the projector on right now?',
                     'options': [{'id': 'live', 'label': 'Live view'}, {'id': 'saved', 'label': 'Saved observations'}]},
                    {'id': 'morning', 'label': 'Which objects were detected in this morning’s 10:30 photo?',
                     'options': [{'id': 'live', 'label': 'Live view'}, {'id': 'saved', 'label': 'Saved observations'}]},
                ],
                'answers': {'projector': 'live', 'morning': 'saved'},
                'feedback': {
                    'projector': {'saved': 'Saved photos can be up to 10 minutes old, and none are taken outside school hours. “Right now” needs live view.'},
                    'morning': {'live': 'Live view shows only the present moment and keeps no history or detections.'},
                },
                'hints': ['Ask yourself: is the question about now, or about a moment that already happened?',
                          'Live view never shows the past. Detections only exist for saved photos.'],
            },
            {
                'id': 'meet-jarvis.challenge', 'stage': 'challenge', 'kind': 'form',
                'title': 'Choose the right tool',
                'prompt': 'Your group left a laptop on the left desk at lunch. After school, a teammate asks whether Jarvis reported it missing during the afternoon.',
                'fields': [
                    {'id': 'feature', 'label': 'Which feature answers this?',
                     'options': [{'id': 'live', 'label': 'Live view'},
                                 {'id': 'archive', 'label': 'Changes in the capture archive'},
                                 {'id': 'spotify', 'label': 'Spotify controls'},
                                 {'id': 'briefing', 'label': 'Mission briefing'}]},
                    {'id': 'check', 'label': 'Before you trust the answer, what should you check?',
                     'options': [{'id': 'time', 'label': 'When each capture was taken'},
                                 {'id': 'fps', 'label': 'The live video frame rate'},
                                 {'id': 'volume', 'label': 'The speaker volume'}]},
                ],
                'answers': {'feature': 'archive', 'check': 'time'},
                'feedback': {
                    'feature': {'live': 'Live view shows the room now. It cannot tell you what happened this afternoon.',
                                'spotify': 'Spotify controls only music.',
                                'briefing': 'The briefing is the class plan, not observations of the room.'},
                    'check': {'fps': 'Frame rate is about live video, not saved observations.',
                              'volume': 'Volume has nothing to do with saved observations.'},
                },
                'hints': ['The question is about the past, and about an object being reported missing.',
                          'Saved observations can be minutes old. What tells you how old they are?'],
            },
        ],
    },
    {
        'id': 'music-commands',
        'title': 'Music commands',
        'objective': 'Request a song and stop playback using commands the Jarvis router supports.',
        'explanation': [
            'Say “Hey Jarvis”, wait for it to listen, then say one command. Here you type the command you would say after “Hey Jarvis”.',
            {'list': [
                'Request a song: play <song>. Jarvis searches Spotify and plays the first match. You may add the artist (play <song> by <artist>) or say play the song <song>.',
                'Stop: stop the music, pause the music, stop the song, or stop Spotify. All of these pause Spotify.',
            ]},
            'Watch out for these:',
            {'list': [
                'Words after the song name become part of the Spotify search.',
                'Jarvis checks skip commands first, so a request containing “next”, “skip”, “previous”, or “last” skips a track instead.',
                '“Jarvis stop” cancels Jarvis’s reply, not the music. “Pause Jarvis” pauses Jarvis itself.',
            ]},
            'Training songs are made up. This page only simulates Jarvis’s reply: no music plays and no speaker or Spotify account is used. A completed task shows you know the command, not that a device responded.',
        ],
        'example': {'title': 'Worked example', 'kind': 'terminal', 'lines': [
            {'input': 'play Signal Bloom by The Examples'},
            {'output': '[TRAINING SIMULATION] Playing Signal Bloom by The Examples. No audio was played.'},
            {'input': 'stop the music'},
            {'output': '[TRAINING SIMULATION] Music paused. No device was contacted.'},
        ]},
        'tasks': [
            {
                'id': 'music-commands.practice', 'stage': 'practice', 'kind': 'command',
                'title': 'Request a training song',
                'prompt': 'Type the command that asks Jarvis to play the training song “Neon Harbor” by Static Wave.',
                'song': SONGS['practice'],
                'steps': [{'intent': 'spotify_play', 'song': SONGS['practice']}],
                'hints': ['Song requests start with the word “play”.',
                          'Put the song title right after “play”. Adding “by Static Wave” is optional.',
                          'Don’t add anything after the song or artist name; extra words become part of the search.'],
            },
            {
                'id': 'music-commands.challenge', 'stage': 'challenge', 'kind': 'command',
                'title': 'Play, then stop',
                'prompt': 'Request “Orbit Lines” by Glass Signal. Then stop playback.',
                'song': SONGS['challenge'],
                'steps': [{'intent': 'spotify_play', 'song': SONGS['challenge']},
                          {'intent': 'spotify_pause'}],
                'hints': ['Two commands, one at a time: first the request, then the stop.',
                          'To stop, say what to stop: music, song, or Spotify.',
                          'Revisit the worked example above if you are unsure of the wording.'],
            },
        ],
    },
    {
        'id': 'images-detections',
        'title': 'Images and detections',
        'objective': 'Open a saved capture, switch to its detection overlay, and find a specific detected object.',
        'explanation': [
            'You open saved captures on the website, not by voice:',
            {'list': [
                'In the Capture archive, choose a picture from Daily captures.',
                'Above the image, switch between Photo and Detection overlay. The overlay outlines and labels what SAM3 detected.',
                'The Object inspector lists each detection, numbered within that picture (chair 1, chair 2). Select one in the list, or click it in the picture, to highlight it and see its details.',
            ]},
            'By voice, “open the latest image” and “open the latest masked image” open only the newest capture, on the Jarvis computer’s own screen.',
            'The archive below uses training captures. They are drawn scenes, not real photos.',
        ],
        'example': {'title': 'Worked example', 'kind': 'steps', 'lines': [
            'Goal: find the monitor in the 8:10 capture.',
            'Daily captures → 8:10 AM.',
            'Detection overlay → the monitor is outlined and labeled “monitor 1”.',
            'Object inspector → monitor 1 → its details show the position.',
        ]},
        'tasks': [
            {
                'id': 'images-detections.practice', 'stage': 'practice', 'kind': 'archive',
                'title': 'Open a capture and its overlay',
                'prompt': 'Open the 8:20 AM training capture, then switch it to the detection overlay.',
                'set': 'lesson-images',
                'expect': {'capture': 'T-101', 'view': 'overlay'},
                'hints': ['Daily captures lists the pictures by time.',
                          'After selecting 8:20 AM, look for the Photo / Detection overlay switch above the image.'],
            },
            {
                'id': 'images-detections.challenge', 'stage': 'challenge', 'kind': 'archive',
                'title': 'Find a specific detection',
                'prompt': 'In the 8:30 AM training capture, find the phone on the desk below the window and select it in the Object inspector.',
                'set': 'lesson-images',
                'expect': {'capture': 'T-102', 'detection': 'phone 2'},
                'hints': ['The window is on the left wall.',
                          'This picture has more than one phone. Detection numbers don’t tell you where something is.',
                          'Select each phone in the Object inspector and read its position.'],
            },
        ],
    },
    {
        'id': 'object-changes',
        'title': 'Understand object changes',
        'objective': 'Read new, missing, and returned events, and decide what they really tell you.',
        'explanation': [
            'After each saved capture is analyzed, Jarvis compares it with the objects it is tracking. Each tracked object has a designated location: the area where it was first detected.',
            {'list': [
                'New object (NEW OBJECT DETECTED: phone_3): a detection that does not match any tracked object’s location. A moved object can show up as new.',
                'Object missing (LAPTOP_1 MISSING FROM DESIGNATED LOCATION): the object was not detected in its location in 2 analyzed captures in a row.',
                'Object returned (laptop_1 RETURNED TO DESIGNATED LOCATION): a missing object was detected in its location again.',
                'People changed (PERSON COUNT CHANGED: 1 -> 3): the number of detected people changed.',
            ]},
            '“Missing” means “not detected,” not “removed.” A person, a bag, or bad lighting can hide an object, and detections scoring below 50% are ignored. Check the photo before you conclude anything.',
        ],
        'example': {'title': 'Worked example', 'kind': 'steps', 'lines': [
            'Event: CHAIR_1 MISSING FROM DESIGNATED LOCATION.',
            'Photo: a coat is draped over the chair at the left desk.',
            'Interpretation: the chair is probably still there; the coat hid it from the detector.',
            'Next step: check a later capture or live view before reporting anything.',
        ]},
        'tasks': [
            {
                'id': 'object-changes.practice', 'stage': 'practice', 'kind': 'form',
                'title': 'Read a new-object event',
                'prompt': 'Look at the 9:00 AM training capture and its recorded change.',
                'capture': 'T-103',
                'fields': [
                    {'id': 'meaning', 'label': 'What does “NEW OBJECT DETECTED: phone_3” tell you?',
                     'options': [{'id': 'untracked', 'label': 'Jarvis detected a phone where it was not tracking one before'},
                                 {'id': 'bought', 'label': 'Someone bought a new phone'},
                                 {'id': 'removed', 'label': 'A phone was removed from the room'},
                                 {'id': 'third', 'label': 'There are exactly three phones in the picture'}]},
                ],
                'answers': {'meaning': 'untracked'},
                'feedback': {'meaning': {
                    'bought': 'Jarvis can’t know where an object came from. It only compares detections with tracked locations.',
                    'removed': 'A removal would show up as “missing” after two captures, not as “new”.',
                    'third': 'The number in phone_3 is a tracking id, not a count of phones in this picture.'}},
                'hints': ['Compare the event name with the definitions above.',
                          'The number in an object id is an id, not a count.'],
            },
            {
                'id': 'object-changes.challenge', 'stage': 'challenge', 'kind': 'form',
                'title': 'Investigate a missing laptop',
                'prompt': 'Jarvis recorded changes in the 9:20 AM training capture. Inspect the picture and its events, then answer.',
                'capture': 'T-104',
                'fields': [
                    {'id': 'observed', 'label': 'What did Jarvis actually observe?',
                     'options': [{'id': 'not_detected', 'label': 'It did not detect laptop_1 in its location in two analyzed captures in a row'},
                                 {'id': 'saw_taken', 'label': 'It saw someone take the laptop'},
                                 {'id': 'battery', 'label': 'The laptop’s battery died'},
                                 {'id': 'moved', 'label': 'It detected the laptop in a new spot'}]},
                    {'id': 'explanation', 'label': 'What is the most likely explanation in this picture?',
                     'options': [{'id': 'blocked', 'label': 'A person is standing in front of the laptop, hiding it'},
                                 {'id': 'gone', 'label': 'The laptop has left the room'},
                                 {'id': 'offline', 'label': 'The camera is offline'}]},
                    {'id': 'next', 'label': 'What should you do before reporting the laptop missing?',
                     'options': [{'id': 'verify', 'label': 'Check a later capture or the live view'},
                                 {'id': 'report', 'label': 'Report it stolen right away'},
                                 {'id': 'restart', 'label': 'Restart Jarvis'}]},
                ],
                'answers': {'observed': 'not_detected', 'explanation': 'blocked', 'next': 'verify'},
                'feedback': {
                    'observed': {'saw_taken': 'Jarvis compares saved photos; it does not watch actions happen.',
                                 'battery': 'Jarvis cannot see whether a device is on or charged.',
                                 'moved': 'A detection in a new spot would appear as a new object, and there is no such event here.'},
                    'explanation': {'gone': 'Look closely at the left desk. Is the laptop really gone, or just hidden?',
                                    'offline': 'An offline camera would not produce a new analyzed photo at all.'},
                    'next': {'report': 'A missed detection is not proof of removal.',
                             'restart': 'Nothing is broken. The detector simply could not see the laptop.'},
                },
                'hints': ['Switch to the detection overlay. Which objects did Jarvis detect near the left desk?',
                          'Missing means “not detected in its location twice in a row,” and nothing more.'],
            },
        ],
    },
    {
        'id': 'changes-filter',
        'title': 'Find useful captures',
        'objective': 'Use the changes-only filter to find captures where Jarvis recorded a change.',
        'explanation': [
            'A school day can have 46 scheduled captures. In Daily captures, turn on “Captures with changes only” to list only captures whose analysis recorded at least one change.',
            {'list': [
                'Hidden: captures with “No confirmed changes” and captures marked “Not analyzed”.',
                'A people-count change counts as a change too.',
                'The filter changes only the list. It doesn’t change any picture or saved data, and it turns off when you reload the page.',
            ]},
        ],
        'example': {'title': 'Worked example', 'kind': 'steps', 'lines': [
            'A day with 6 captures: 1 not analyzed, 2 with no confirmed changes, 3 with changes.',
            'With the filter on, the list reads “3 of 6 captures on this day shown”.',
            'Select a capture, then read Changes in this capture below the picture.',
        ]},
        'tasks': [
            {
                'id': 'changes-filter.practice', 'stage': 'practice', 'kind': 'archive',
                'title': 'Turn on the filter',
                'prompt': 'Turn on the changes-only filter in this training day’s Daily captures.',
                'set': 'lesson-filter',
                'expect': {'filter': True},
                'hints': ['The filter is a checkbox in the Daily captures panel.'],
            },
            {
                'id': 'changes-filter.challenge', 'stage': 'challenge', 'kind': 'archive',
                'title': 'Report a returned object',
                'prompt': 'With the filter on, open the capture where an object came back to its designated location. Then complete the report.',
                'set': 'lesson-filter',
                'expect': {'filter': True, 'capture': 'T-205'},
                'fields': [
                    {'id': 'event_type', 'label': 'Event type', 'options': EVENT_TYPE_OPTIONS},
                    {'id': 'object', 'label': 'Object',
                     'options': [{'id': 'chair_2', 'label': 'chair_2'}, {'id': 'laptop_1', 'label': 'laptop_1'},
                                 {'id': 'phone_2', 'label': 'phone_2'}, {'id': 'monitor_1', 'label': 'monitor_1'}]},
                    {'id': 'meaning', 'label': 'What it means',
                     'options': [{'id': 'redetected', 'label': 'It was detected in its location again after being reported missing'},
                                 {'id': 'purchased', 'label': 'A new one was added to the room'},
                                 {'id': 'relocated', 'label': 'It was moved to a different spot'},
                                 {'id': 'people', 'label': 'More people sat down'}]},
                ],
                'answers': {'event_type': 'object_returned', 'object': 'chair_2', 'meaning': 'redetected'},
                'feedback': {'meaning': {'purchased': 'Jarvis can’t know whether something is new to the room. That event would be a new-object event anyway.',
                                         'relocated': 'A move to a new spot would appear as a new object, not a return.',
                                         'people': 'People changes are their own event type.'}},
                'hints': ['Each listed capture shows how many changes it recorded. Open them and read Changes in this capture.',
                          'Look for the word RETURNED.'],
            },
        ],
    },
    {
        'id': 'final-mission',
        'title': 'Final mission',
        'final': True,
        'objective': 'Combine music commands, capture inspection, and event interpretation on your own.',
        'explanation': [
            'This mission uses new examples and gives no step-by-step instructions. You can reopen any lesson at any time, and you can retry as often as you need.',
            'Hints point you back to the lessons; they don’t give answers.',
        ],
        'example': {'title': 'What a complete answer looks like', 'kind': 'steps', 'lines': [
            'Find the capture, open the view you need, and select the evidence.',
            'Answer from what the event actually means and what the picture shows, not from the alarming wording.',
        ]},
        'tasks': [
            {
                'id': 'final-mission.warmup', 'stage': 'practice', 'kind': 'form',
                'title': 'Readiness check',
                'prompt': 'Music is playing during work time and the teacher asks for quiet.',
                'fields': [
                    {'id': 'stop', 'label': 'Which command stops the music?',
                     'options': [{'id': 'jarvis_stop', 'label': 'Jarvis stop'},
                                 {'id': 'pause_jarvis', 'label': 'Pause Jarvis'},
                                 {'id': 'stop_spotify', 'label': 'Stop Spotify'},
                                 {'id': 'stop_listening', 'label': 'Stop listening'}]},
                ],
                'answers': {'stop': 'stop_spotify'},
                'feedback': {'stop': {'jarvis_stop': 'That cancels Jarvis’s current reply; the music keeps playing.',
                                      'pause_jarvis': 'That pauses Jarvis itself, and the music keeps playing.',
                                      'stop_listening': 'That ends the conversation; the music keeps playing.'}},
                'hints': ['Review “Watch out for these” in Music commands.'],
            },
            {
                'id': 'final-mission.music', 'stage': 'challenge', 'kind': 'command',
                'title': 'Music request',
                'prompt': 'A classmate asks for “Paper Satellites” by The Calibrators. When work time ends, the music needs to stop.',
                'song': SONGS['final'],
                'steps': [{'intent': 'spotify_play', 'song': SONGS['final']},
                          {'intent': 'spotify_pause'}],
                'hints': ['Review Mission 2: Music commands.'],
            },
            {
                'id': 'final-mission.inspect', 'stage': 'challenge', 'kind': 'archive',
                'title': 'Find the evidence',
                'prompt': 'Jarvis reported CHAIR_3 missing this afternoon. Find that capture, show its detections, and select the chair that is out of its usual place.',
                'set': 'final',
                'expect': {'capture': 'T-304', 'view': 'overlay', 'detection': 'chair 1'},
                'hints': ['Review Mission 5: Find useful captures.',
                          'Compare with an earlier capture to see where the chairs usually are. Review Mission 3 for detection numbers.'],
            },
            {
                'id': 'final-mission.interpret', 'stage': 'challenge', 'kind': 'form',
                'title': 'Explain what happened',
                'prompt': 'Use this afternoon’s training captures and their events to answer.',
                'capture': 'T-304',
                'fields': [
                    {'id': 'happened', 'label': 'What most likely happened to chair_3?',
                     'options': [{'id': 'moved', 'label': 'It was moved, so Jarvis tracked it as a new object and later reported its original spot empty'},
                                 {'id': 'removed', 'label': 'It was taken out of the room'},
                                 {'id': 'camera', 'label': 'The camera stopped working'},
                                 {'id': 'duplicate', 'label': 'A fourth chair was brought into the room'}]},
                    {'id': 'restore', 'label': 'If the chair goes back to its usual spot, which event should a later analyzed capture show?',
                     'options': EVENT_TYPE_OPTIONS},
                ],
                'answers': {'happened': 'moved', 'restore': 'object_returned'},
                'feedback': {'happened': {'removed': 'Count the chairs in the picture before deciding something left the room.',
                                          'camera': 'The camera kept producing analyzed captures.',
                                          'duplicate': 'Compare the number of chairs with earlier captures.'}},
                'hints': ['Review Mission 4: Understand object changes.',
                          'Read every event recorded this afternoon, not only the missing one.'],
            },
        ],
    },
]

PUBLIC_TASK_KEYS = ('id', 'stage', 'kind', 'title', 'prompt', 'fields', 'capture', 'set', 'song')
PRIVATE_KEYS = ('answers', 'feedback', 'steps', 'expect', 'hints')

TASKS = {task['id']: (mission, task) for mission in MISSIONS for task in mission['tasks']}
REQUIRED_TASKS = [task['id'] for mission in MISSIONS for task in mission['tasks']]


def public_task(task):
    value = {key: task[key] for key in PUBLIC_TASK_KEYS if key in task}
    value['hint_total'] = len(task.get('hints', []))
    if task['kind'] == 'command':
        value['step_total'] = len(task['steps'])
    return value


def validate_catalog():
    """Fail fast on authoring mistakes. Called at import and by tests."""
    from onboarding_fixtures import CAPTURES, SETS, detection_by_label
    seen = set()
    for mission in MISSIONS:
        assert mission['id'] not in seen, mission['id']
        seen.add(mission['id'])
        assert mission['tasks'] and mission['objective'] and mission['explanation'] and mission['example']
        for task in mission['tasks']:
            assert task['id'].startswith(mission['id'] + '.'), task['id']
            assert task['kind'] in {'form', 'command', 'archive'}, task['id']
            assert task.get('hints'), task['id']
            for field in task.get('fields', []):
                assert task['answers'][field['id']] in {o['id'] for o in field['options']}, task['id']
            if 'capture' in task:
                assert task['capture'] in CAPTURES, task['id']
            if task['kind'] == 'archive':
                assert task['set'] in SETS, task['id']
                expect = task['expect']
                if 'capture' in expect:
                    assert expect['capture'] in SETS[task['set']], task['id']
                if 'detection' in expect:
                    assert detection_by_label(expect['capture'], expect['detection']), task['id']
        assert any(t['stage'] == 'practice' for t in mission['tasks']), mission['id']
        assert any(t['stage'] == 'challenge' for t in mission['tasks']), mission['id']
    assert MISSIONS[-1].get('final'), 'The final mission must be last'
