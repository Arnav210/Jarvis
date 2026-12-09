"""Declarative Jarvis onboarding journey: eight missions of small activities.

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
  shell    Linux Lab: work in a real sandboxed terminal,     private: check, answers, feedback
           then answer (graded by linux_lab.check)

Linux Lab text may use {project} and {home}; they become the configured
project folder and home folder inside the sandbox.

Linux Lab examples must work from where the learner is. An example either
starts by going somewhere absolute (cd {project}/...) or names its 'start'
folder, which the page compares with the terminal's real folder. Every
program an example runs is explained in 'commands' ([term, meaning]) in that
activity or an earlier one; validate_catalog enforces both. An example with
example_kind 'python' is code to type into a file, not into the shell.
"""
from __future__ import annotations

import shlex

import linux_lab_workspace as lab_workspace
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

KINDS = [
    {'id': 'bash', 'label': 'Bash command'},
    {'id': 'voice', 'label': 'Jarvis voice command'},
    {'id': 'website', 'label': 'Website control'},
    {'id': 'none', 'label': 'Not a program here'},
]
LAB_LATEST = lab_workspace.SAMPLE_REPORT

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
        'id': 'linux-basics',
        'title': 'Linux Lab: find your way',
        'lab': True,
        'summary': 'Move around the Jarvis folders and find code from a real terminal.',
        'tasks': [
            {
                'id': 'linux-basics.root', 'kind': 'shell', 'lab': 1, 'title': 'Where am I?',
                'goal': 'A terminal always works inside one folder, its working directory. Commands act on that folder unless you name another.',
                'example': 'pwd\nls\ncd Jarvis', 'start': '{home}',
                'commands': [['pwd', 'prints the folder you are in'], ['ls', 'lists what is inside the folder you are in'],
                             ['cd FOLDER', 'moves you into FOLDER; cd on its own takes you home']],
                'instruction': 'Go to the Jarvis project folder, {project}.',
                'check': {'cwd': '', 'where': 'This asks for the Jarvis project folder.'},
                'hints': ['The terminal starts in your home folder, {home}. Run ls to see Jarvis in it.',
                          'On the classroom computer the project is /home/toby/Jarvis. In your own copy it is wherever you cloned it. Here it is {project}.',
                          'cd on its own always takes you back home.'],
            },
            {
                'id': 'linux-basics.frontend', 'kind': 'shell', 'lab': 1, 'title': 'Find the dashboard code',
                'goal': 'The website code is in Jarvis-Web: the server in backend, the page and its JavaScript in frontend.',
                'example': 'cd Jarvis-Web\nls', 'start': '{project}',
                'instruction': 'Go to the folder that contains the dashboard JavaScript, app.js.',
                'check': {'cwd': 'Jarvis-Web/frontend', 'where': 'app.js isn’t in this folder.'},
                'hints': ['Run ls in each folder to decide where to go next.',
                          'Press Tab to finish a folder name for you.',
                          'From the project folder, find . -name app.js prints where it is.'],
            },
            {
                'id': 'linux-basics.relative', 'kind': 'shell', 'lab': 1, 'title': 'Relative and absolute',
                'goal': 'An absolute path starts with / and works from anywhere. A relative path starts where you are, and .. means the folder above.',
                'example': 'cd ../backend\npwd', 'start': '{project}/Jarvis-Web/frontend',
                'commands': [['..', 'means the folder above the one you are in']],
                'instruction': 'From frontend, go to the backend folder beside it using a relative path. Then type its absolute path.',
                'check': {'cwd': 'Jarvis-Web/backend', 'where': 'This asks for the backend folder in Jarvis-Web.',
                          'values': {'absolute': 'backend_path'}},
                'fields': [{'id': 'absolute', 'label': 'Absolute path of this folder', 'input': 'text', 'placeholder': '/home/…'}],
                'feedback': {'absolute': {'wrong': 'An absolute path starts with / . Type exactly what pwd prints.'}},
                'hints': ['../backend means: up one folder, then into backend.', 'pwd prints the absolute path.'],
            },
            {
                'id': 'linux-basics.find', 'kind': 'shell', 'lab': 2, 'title': 'Find a file',
                'goal': 'Jarvis has hundreds of files. Instead of opening folders one by one, let the computer search them.',
                'example': "cd {project}\nfind . -type f -name object_monitor.py -not -path '*/backups/*'",
                'commands': [['find . -name NAME', 'searches this folder (.) and every folder inside it for files called NAME'],
                             ['-type f', 'files only, not folders'], ["-not -path '*/backups/*'", 'skips anything inside a backups folder']],
                'instruction': 'Find the object monitor script Jarvis runs today, and type its path.',
                'check': {'values': {'path': 'monitor_path'}},
                'fields': [{'id': 'path', 'label': 'Path of object_monitor.py', 'input': 'text', 'placeholder': './…'}],
                'feedback': {'path': {
                    'wrong': 'Type the path find prints when backups are skipped.',
                    'object_monitor/backups/object_monitor.py': 'That is an old backup copy. Add -not -path \'*/backups/*\' to skip it.',
                    'object_monitor/object_monitor/object_monitor.py': 'Older notes used that path, but the script moved. Type what find prints.'}},
                'hints': ['Run find once without -not -path to see the old backup copy as well.',
                          'Older notes mention object_monitor/object_monitor/object_monitor.py. That folder now holds only the monitor’s saved state.'],
            },
            {
                'id': 'linux-basics.grep', 'kind': 'shell', 'lab': 2, 'title': 'Search inside files',
                'goal': 'To learn where the code uses something, search the text inside the files.',
                'example': "cd {project}\n"
                           "grep -nE 'changes.json|previous_capture|RUN_EVENTS' src/jarvis/vision/object_monitor.py\n"
                           "grep -nE 'changes.json|change_log|object-monitor' Jarvis-Web/backend/server.py",
                'commands': [['grep PATTERN FILE', 'prints the lines of FILE that contain PATTERN'], ['-n', 'adds each line’s number'],
                             ["-E 'a|b'", 'lets | mean “or”: lines with a or b']],
                'instruction': 'Find where the website backend reads a capture’s change report, changes.json. Type one line number.',
                'check': {'values': {'line': 'report_reads'}},
                'fields': [{'id': 'line', 'label': 'Line number in server.py', 'input': 'number'}],
                'feedback': {'line': {'wrong': 'Pick a server.py line that reads changes.json: it calls read_text or saved_json on it.'}},
                'hints': ['Run grep from the project folder, or give the whole path to server.py.',
                          'The object monitor writes changes.json; server.py reads it for the website.'],
            },
            {
                'id': 'linux-basics.less', 'kind': 'shell', 'lab': 2, 'title': 'Read a long file',
                'goal': 'app.js is far too long for one screen. Read it a page at a time and search inside it.',
                'example': 'cd {project}\nless Jarvis-Web/frontend/app.js',
                'commands': [['less FILE', 'shows FILE one screen at a time: Space goes down, b goes back, /word searches, n finds the next match, q quits']],
                'instruction': 'Open app.js in less and search for /api/latest. Which function asks the server for the daily captures? Quit less, then answer.',
                'check': {'idle': True, 'values': {'function': 'latest_function'}},
                'fields': [{'id': 'function', 'label': 'Function name', 'input': 'text'}],
                'feedback': {'function': {'wrong': 'Look for the line starting with function just above the /api/latest match.'}},
                'hints': ['Inside less, type /api/latest and press Enter.', 'Press q to quit less and get your prompt back.'],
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
        'id': 'linux-practice',
        'title': 'Linux Lab: investigate and run',
        'lab': True,
        'summary': 'Read a saved capture, fix a Python script, and check Jarvis from the terminal.',
        'tasks': [
            {
                'id': 'linux-practice.open', 'kind': 'shell', 'lab': 3, 'title': 'Open a capture folder',
                'goal': 'Every analyzed photo gets a folder in Masks/runs, named for when it was taken. Masks/latest points to the newest. This day is a labeled training sample.',
                'example': 'cd {project}/Masks/latest\nls\nls raw_masks | head',
                'commands': [['ls FOLDER', 'lists another folder without going into it'],
                             ['A | head', '| passes what A prints to the next command; head keeps only the first 10 lines']],
                'instruction': 'Go into the newest capture folder and list it. Which folder holds one black-and-white mask per detection?',
                'check': {'cwd': 'Masks/runs/' + LAB_LATEST, 'where': 'This asks for the newest capture folder, Masks/latest.'},
                'fields': [{'id': 'masks', 'label': 'One mask per detection', 'options': [
                    {'id': 'raw_masks', 'label': 'raw_masks/'}, {'id': 'overlays', 'label': 'overlays/'},
                    {'id': 'combined', 'label': 'combined_overlay.png'}]}],
                'answers': {'masks': 'raw_masks'},
                'feedback': {'masks': {
                    'overlays': 'overlays/ has one picture per detection, with its outline drawn on the photo.',
                    'combined': 'combined_overlay.png is a single picture with every detection drawn on it.'}},
                'hints': ['original.jpg is the photo, manifest.json lists what SAM3 found, and changes.json is the object monitor’s report.',
                          'Mask files are named after the prompt and its number in this picture, like chair_0.png.'],
            },
            {
                'id': 'linux-practice.report', 'kind': 'shell', 'lab': 3, 'title': 'Read the change report',
                'goal': 'changes.json is what the object monitor recorded for one capture: a list of changes it saw.',
                'example': 'cd {project}/Masks/latest\ncat changes.json',
                'commands': [['cat FILE', 'prints a whole file at once']],
                'instruction': 'Which object returned to its place, and how many new-object events are there?',
                'check': {'values': {'returned': 'returned', 'new': 'new_count'}},
                'fields': [{'id': 'returned', 'label': 'Returned object', 'input': 'text'},
                           {'id': 'new', 'label': 'New-object events', 'input': 'number'}],
                'feedback': {'returned': {'wrong': 'Look for RETURNED TO DESIGNATED LOCATION.'},
                             'new': {'wrong': 'Count only events whose "event" is "new_object", not every change.'}},
                'hints': ['Each change has an "event" type and a "message".',
                          'grep -c new_object changes.json counts the lines that mention new_object.'],
            },
            {
                'id': 'linux-practice.previous', 'kind': 'shell', 'lab': 3, 'title': 'Which photo came before?',
                'goal': 'Each report says which earlier capture it was compared with: its previous_capture.',
                'example': 'cd {project}/Masks/latest\npython3 -m json.tool manifest.json | head -20\ngrep previous_capture changes.json',
                'commands': [['python3 -m json.tool FILE', 'prints a JSON file neatly, one value per line'],
                             ['head -20', 'keeps the first 20 lines instead of 10']],
                'instruction': 'Which capture did Jarvis compare this one with? Why isn’t it the 10:10 folder?',
                'check': {'values': {'previous': 'previous'}},
                'fields': [{'id': 'previous', 'label': 'previous_capture', 'input': 'text'},
                           {'id': 'why', 'label': 'Why not 10:10?', 'options': [
                               {'id': 'unfinished', 'label': 'The 10:10 run has no report: the monitor never finished it'},
                               {'id': 'clock', 'label': 'The camera clock was wrong at 10:10'},
                               {'id': 'deleted', 'label': 'Jarvis deleted the 10:10 photo'}]}],
                'answers': {'why': 'unfinished'},
                'feedback': {'previous': {'wrong': 'Copy the previous_capture value from changes.json.'},
                             'why': {'clock': 'The folder names and captured_at times agree.',
                                     'deleted': 'ls .. shows the 10:10 folder is still there. Does it have a changes.json?'}},
                'hints': ['ls .. lists every run folder. Check which ones have changes.json.',
                          'The monitor compares with the last capture it finished, which isn’t always the photo just before.'],
            },
            {
                'id': 'linux-practice.fix', 'kind': 'shell', 'lab': 4, 'title': 'Fix a Python script',
                'goal': 'When Python finds a mistake it stops and names the line. Read the error, fix that line, and run the program again.',
                'example': 'cd {project}/labs\npython3 report_summary.py\nnano report_summary.py',
                'commands': [['python3 FILE.py', 'runs the Python program in FILE.py'],
                             ['nano FILE', 'edits FILE in the terminal: Ctrl+O then Enter saves, Ctrl+X exits']],
                'instruction': 'Run report_summary.py. Python stops with an error: fix it in nano, save, and run it again until it prints the number of events.',
                'check': {'program': 'fix'},
                'hints': ['Read the last line of the error and the line number it names.',
                          'In Python, a line starting with “with” must end with a colon (:).',
                          'This script is a training copy in labs/. It changes nothing.'],
            },
            {
                'id': 'linux-practice.messages', 'kind': 'shell', 'lab': 4, 'title': 'Print every message',
                'goal': 'The script prints how many events there are. Now make it print what each one says.',
                'example': 'for change in changes:\n    print(change["message"])', 'example_kind': 'python',
                'commands': [['for item in LIST:', 'Python: runs the indented lines below it once for each item'],
                             ['Ctrl+K', 'in nano, cuts the line the cursor is on']],
                'instruction': 'Make the script print the count, then each event’s message, and nothing else. It is checked with other reports too.',
                'check': {'program': 'messages'},
                'hints': ['Remove the DEBUG line: put the cursor on it and press Ctrl+K.',
                          'Indent the print inside the loop with four spaces.',
                          'Run python3 report_summary.py after each save to see what it prints.'],
            },
            {
                'id': 'linux-practice.pipeline', 'kind': 'shell', 'lab': 5, 'title': 'From photo to report',
                'goal': 'bin/run_sam.sh waits for new photos in Footage. For each one it runs SAM3. Only if SAM3 succeeds does it run the object monitor, which saves changes.json. The website then reads that file.',
                'example': "cd {project}\ngrep -nE 'SCRIPT|failed|skipped' bin/run_sam.sh",
                'instruction': 'What happens to a new photo when SAM3 fails?',
                'fields': [{'id': 'fails', 'label': 'When SAM3 fails…', 'options': [
                    {'id': 'skipped', 'label': 'The object monitor is skipped, so there is no change report'},
                    {'id': 'monitor', 'label': 'The object monitor runs anyway'},
                    {'id': 'deleted', 'label': 'The photo is deleted'}]}],
                'answers': {'fails': 'skipped'},
                'feedback': {'fails': {'monitor': 'Read the lines after “SAM3 processing failed” in bin/run_sam.sh.',
                                       'deleted': 'run_sam.sh never deletes photos.'}},
                'hints': ['Read bin/run_sam.sh with less and look for “Object monitor skipped”.'],
            },
            {
                'id': 'linux-practice.processes', 'kind': 'shell', 'lab': 5, 'title': 'Is the watcher running?',
                'goal': 'A running program is a process, and each process has a number: its process ID, or PID.',
                'example': "pgrep -af 'run_sam.sh|sam3_process.py|object_monitor.py'",
                'commands': [['pgrep -af PATTERN', 'lists running programs whose command matches PATTERN, each with its PID']],
                'instruction': 'Find the PID of the training watcher. No other line shows up: what does that mean?',
                'check': {'values': {'pid': 'watcher_pid'}},
                'fields': [{'id': 'pid', 'label': 'PID of run_sam.sh', 'input': 'number'},
                           {'id': 'meaning', 'label': 'No sam3_process.py or object_monitor.py line means…', 'options': [
                               {'id': 'waiting', 'label': 'No photo is being processed; the watcher is waiting'},
                               {'id': 'broken', 'label': 'SAM3 is broken'},
                               {'id': 'off', 'label': 'Jarvis is turned off'}]}],
                'answers': {'meaning': 'waiting'},
                'feedback': {'pid': {'wrong': 'Type the number at the start of the run_sam.sh line.'},
                             'meaning': {'broken': 'SAM3 only runs for a few minutes after each new photo. Not seeing it isn’t an error.',
                                         'off': 'The watcher line shows Jarvis is waiting for photos.'}},
                'hints': ['This training watcher only waits. It never runs SAM3.',
                          'Between photos on the classroom computer you would also see only run_sam.sh.'],
            },
            {
                'id': 'linux-practice.empty', 'kind': 'shell', 'lab': 5, 'title': 'Count the reports',
                'goal': 'Every finished capture has a report. A missing report or an empty result can be normal: find out why before calling it a failure.',
                'example': 'cd {project}\nfind Masks/runs -name changes.json -print\nfind Masks/runs -name changes.json -print | wc -l',
                'commands': [['-print', 'makes find print each match (it does this by default too)'],
                             ['A | wc -l', 'counts the lines A prints']],
                'instruction': 'How many reports are there, and which run folder has none?',
                'check': {'values': {'count': 'report_count', 'missing': 'unreported'}},
                'fields': [{'id': 'count', 'label': 'Reports', 'input': 'number'},
                           {'id': 'missing', 'label': 'Run folder without changes.json', 'input': 'text'}],
                'feedback': {'count': {'wrong': 'Count the lines find prints.'},
                             'missing': {'wrong': 'Compare ls Masks/runs with the folders find printed.'}},
                'hints': ['ls Masks/runs lists every run folder.', 'The second example line counts what the first prints.'],
            },
            {
                'id': 'linux-practice.kinds', 'kind': 'shell', 'lab': 6, 'title': 'Three ways to ask Jarvis',
                'goal': 'Bash runs programs you type in a terminal. A Jarvis command is a sentence you say after “Hey Jarvis”. A website control is a button or switch on the dashboard.',
                'example': 'cd {project}\ngrep -n router bin/jarvis-listen\ngrep -n JARVIS_HOME bin/jarvis-status\ntype play',
                'commands': [['type NAME', 'tells you whether bash has a program or command called NAME']],
                'instruction': 'Sort each one. Then name the variable the bin/jarvis-* launchers read to find the project.',
                'check': {'values': {'variable': 'project_variable'}},
                'fields': [
                    {'id': 'pause', 'label': 'python3 src/jarvis/music/jarvis_spotify.py pause', 'options': KINDS},
                    {'id': 'voice', 'label': '“Play Orbit Lines”, said after Hey Jarvis', 'options': KINDS},
                    {'id': 'filter', 'label': '“Captures with changes only”', 'options': KINDS},
                    {'id': 'song', 'label': 'play song, typed in the terminal', 'options': KINDS},
                    {'id': 'variable', 'label': 'Variable for the project folder', 'input': 'text'}],
                'answers': {'pause': 'bash', 'voice': 'voice', 'filter': 'website', 'song': 'none'},
                'feedback': {'pause': {'default': 'It starts with python3 and a file path: you type it in a terminal.'},
                             'voice': {'default': 'You say it out loud; jarvis-listen hands the words to the router.'},
                             'filter': {'default': 'It is a checkbox in Daily captures on the website.'},
                             'song': {'bash': 'There is no play program. Try it: bash answers “command not found”.',
                                      'default': 'Try it in the terminal: there is no play program.'},
                             'variable': {'wrong': 'Look at the project_dir= line in a launcher.'}},
                'hints': ['jarvis-listen passes your words to src/jarvis/assistant/jarvis_assistant.py, the router. The lab doesn’t run the router: it speaks and uses the camera.',
                          'type play tells you whether a program with that name exists.',
                          'object_monitor.py and sam3_process.py don’t read that variable. They always use ~/Jarvis.'],
            },
            {
                'id': 'linux-practice.music', 'kind': 'shell', 'lab': 6, 'title': 'Music from the terminal',
                'goal': 'To play music, Jarvis’s router runs src/jarvis/music/jarvis_spotify.py. In this lab that file is a training adapter: the same commands, no sound.',
                'example': 'cd {project}\npython3 src/jarvis/music/jarvis_spotify.py play Orbit Lines\npython3 src/jarvis/music/jarvis_spotify.py now-playing',
                'commands': [['python3 FILE.py WORDS', 'runs FILE.py and hands it WORDS, here a command and a song title']],
                'instruction': 'From the project folder, play “Orbit Lines”, check what is playing, then pause it.',
                'check': {'music': 'Orbit Lines'},
                'hints': ['python3 src/jarvis/music/jarvis_spotify.py --help lists its commands.',
                          'Pause is its own command: … jarvis_spotify.py pause',
                          'On the classroom computer this program controls the real speakers.'],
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
                    'song', 'step_labels', 'before', 'after', 'example', 'example_kind', 'start', 'commands', 'lab')
PRIVATE_KEYS = ('answers', 'feedback', 'steps', 'expect', 'accept', 'hints', 'check')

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


def example_commands(example):
    """The program names a shell example runs: the first word of each line and after each pipe."""
    names = []
    for line in example.splitlines():
        lexer = shlex.shlex(line, posix=True, punctuation_chars='|')  # a quoted | is grep's "or", not a pipe
        lexer.whitespace_split = True
        starts = True
        for word in lexer:
            if starts:
                names.append(word)
            starts = word == '|'
    return names


def example_runs_anywhere(task):
    """True if the example works from any folder: it starts with an absolute cd, or needs no folder."""
    first = task['example'].splitlines()[0]
    return first.startswith(('cd {project}', 'cd {home}')) or set(example_commands(task['example'])) <= {'pgrep'}


def validate_catalog():
    """Fail fast on authoring mistakes. Called at import and by tests."""
    from linux_lab import VALUE_NAMES
    from onboarding_fixtures import CAPTURES, SETS, detection_by_label
    seen, explained, introduced = set(), set(), set()
    for mission in MISSIONS:
        assert mission['id'] not in seen and mission['summary'] and mission['tasks'], mission['id']
        seen.add(mission['id'])
        for task in mission['tasks']:
            assert task['id'].startswith(mission['id'] + '.'), task['id']
            assert task['kind'] in {'pick', 'command', 'archive', 'compare', 'shell'}, task['id']
            assert task['goal'] and task['instruction'] and task.get('hints'), task['id']
            assert (task['kind'] == 'shell') == bool(mission.get('lab')) == ('lab' in task), task['id']
            for field in task.get('fields', []):
                if 'input' in field:
                    assert task['kind'] == 'shell' and field['input'] in {'text', 'number'}, task['id']
                    assert task['check']['values'][field['id']] in VALUE_NAMES, task['id']
                else:
                    assert task['answers'][field['id']] in {o['id'] for o in field['options']}, task['id']
            if task['kind'] == 'shell':
                assert set(task.get('check', {})) <= {'cwd', 'where', 'idle', 'values', 'program', 'music'}, task['id']
                assert task.get('check', {}).get('program') in {None, 'fix', 'messages'}, task['id']
                for term, meaning in task.get('commands', []):
                    assert term and meaning and term not in explained, (task['id'], term)
                    explained.add(term)
                    introduced.update(example_commands(term))  # 'A | head' introduces head
                if task.get('example') and task.get('example_kind') != 'python':
                    for name in example_commands(task['example']):
                        assert name in introduced, f'{task["id"]}: explain {name} at or before its first use'
                    assert example_runs_anywhere(task) or task.get('start'), \
                        f'{task["id"]}: the example needs a start folder or a first line that goes to one'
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
