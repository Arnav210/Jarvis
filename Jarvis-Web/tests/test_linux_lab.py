"""Linux Lab checks: workspace fidelity, grading, and the real sandbox.

The workspace and catalog tests always run. Sandbox tests start real bubblewrap
shells under systemd user scopes and are skipped (with the reason) on machines
that cannot run them. Nothing here touches the classroom data, the camera,
speakers, Spotify, or the repository working tree.
"""
import ast
import importlib.util
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / 'backend'))
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location('linux_lab_test_server', HERE.parent / 'backend' / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

import linux_lab as lab  # noqa: E402
import linux_lab_workspace as ws  # noqa: E402
import onboarding  # noqa: E402
from onboarding_missions import MISSIONS, REQUIRED_TASKS, TASKS  # noqa: E402
from onboarding_support import temporary_settings  # noqa: E402

LAB_TASKS = [t for m in MISSIONS if m.get('lab') for t in m['tasks']]
KEY = 'a' * 64


def build_workspace(testcase):
    folder = Path(tempfile.mkdtemp(prefix='lab-ws-'))
    testcase.addCleanup(shutil.rmtree, folder)
    home = folder / 'home'
    ws.build(home, 'Jarvis', '/home/learner/Jarvis')
    return home / 'Jarvis'


class WorkspaceTests(unittest.TestCase):
    """The training workspace mirrors the current Jarvis tree and run format."""

    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp(prefix='lab-ws-'))
        ws.build(cls.folder / 'home', 'Jarvis', '/home/learner/Jarvis')
        cls.root = cls.folder / 'home' / 'Jarvis'

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder)

    def test_source_copies_use_current_paths_only(self):
        for name in ws.SOURCE_FILES:
            self.assertEqual((self.root / name).read_bytes(), (REPO / name).read_bytes(), name)
        for name in ws.LAUNCHERS:
            self.assertEqual((self.root / 'bin' / name).read_bytes(), (REPO / 'bin' / name).read_bytes(), name)
        # The old locations are not recreated.
        self.assertFalse((self.root / 'object_monitor/object_monitor/object_monitor.py').exists())
        self.assertFalse((self.root.parent / 'Jarvis-Web').exists())
        found = sorted(str(p.relative_to(self.root)) for p in self.root.rglob('object_monitor.py'))
        self.assertEqual(found, ['object_monitor/backups/object_monitor.py', 'src/jarvis/vision/object_monitor.py'])
        self.assertIn('OLD BACKUP COPY', (self.root / ws.BACKUP).read_text())
        # The monitor's state folder keeps its real (old) name; the script moved.
        monitor = (REPO / 'src/jarvis/vision/object_monitor.py').read_text()
        self.assertIn('MONITOR_DIR = JARVIS / "object_monitor" / "object_monitor"', monitor)
        self.assertTrue((self.root / 'object_monitor/object_monitor/object_state.json').is_file())

    def test_runs_follow_the_sam3_and_monitor_layout(self):
        runs = self.root / 'Masks' / 'runs'
        self.assertEqual(sorted(p.name for p in runs.iterdir()), ws.RUNS)
        self.assertEqual(os.readlink(self.root / 'Masks' / 'latest'), f'runs/{ws.R4}')
        sam3 = (REPO / 'src/jarvis/vision/sam3_process.py').read_text()
        block = sam3[sam3.index('manifest = {'):]
        manifest_keys = re.findall(r'^\s*"(\w+)":', block[:block.index('\n}')], re.M)
        for run_id in ws.RUNS:
            folder = runs / run_id
            self.assertRegex(run_id, r'^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_\d{6}$')
            for name in ('original.jpg', 'combined_overlay.png', 'manifest.json', 'raw_masks', 'overlays'):
                self.assertTrue((folder / name).exists(), (run_id, name))
            manifest = json.loads((folder / 'manifest.json').read_text())
            self.assertEqual(list(manifest), manifest_keys)
            self.assertEqual(manifest['run_id'], run_id)
            self.assertEqual(manifest['detection_count'], len(manifest['detections']))
            for detection in manifest['detections']:
                self.assertIn(detection['prompt'], ws.PROMPTS)
                self.assertTrue((folder / detection['raw_mask']).is_file())
                self.assertTrue((folder / detection['overlay']).is_file())
                self.assertEqual(detection['raw_mask'], f"raw_masks/{detection['prompt']}_{detection['index']}.png")
        self.assertFalse((runs / ws.R3 / 'changes.json').exists())  # SAM3 ran, the monitor did not finish
        prompts = re.search(r'prompts = \[(.*?)\]', sam3, re.S).group(1)
        self.assertEqual(ws.PROMPTS, re.findall(r'"([^"]+)"', prompts))

    def test_reports_follow_object_monitor(self):
        monitor = (REPO / 'src/jarvis/vision/object_monitor.py').read_text()
        block = monitor[monitor.index('report = {'):monitor.index('temporary_file = run_folder')]
        keys = re.findall(r'"(\w+)":', block)
        formats = {
            'new_object': r'^NEW OBJECT DETECTED: [a-z ]+_\d+$',
            'object_missing': r'^[A-Z ]+_\d+ MISSING FROM DESIGNATED LOCATION$',
            'object_returned': r'^[a-z ]+_\d+ RETURNED TO DESIGNATED LOCATION$',
            'person_count_changed': r'^PERSON COUNT CHANGED: \d+ -> \d+$',
        }
        # The monitor builds each message from f-string pieces.
        for piece in ['f"NEW OBJECT DETECTED: "', 'f"MISSING FROM "', 'f"RETURNED TO "', 'f"DESIGNATED LOCATION"',
                      'f"PERSON COUNT CHANGED: "', 'f"{object_id.upper()} "']:
            self.assertIn(piece, monitor)
        for run_id in ws.REPORTS:
            report = json.loads((self.root / 'Masks/runs' / run_id / 'changes.json').read_text())
            self.assertEqual(list(report)[:6], keys[:6])
            self.assertEqual(report['current_capture'], run_id)
            for change in report['changes']:
                self.assertEqual(set(change), {'time', 'event', 'message', 'data'})
                self.assertRegex(change['message'], formats[change['event']])
        # previous_capture is the last run the monitor finished, not the photo just before.
        self.assertEqual(ws.PREVIOUS_CAPTURE, ws.R2)
        self.assertLess(ws.RUNS.index(ws.PREVIOUS_CAPTURE), ws.RUNS.index(ws.R3))
        self.assertEqual((ws.NEW_OBJECT_COUNT, ws.CHANGE_COUNT, ws.REPORT_COUNT), (7, 9, 3))
        state = json.loads((self.root / 'object_monitor/object_monitor/object_state.json').read_text())
        self.assertEqual(state['last_run_id'], ws.R4)
        events = [json.loads(line) for line in (self.root / 'object_monitor/object_monitor/events.jsonl').read_text().splitlines()]
        self.assertEqual(sum(e['event'] == 'new_object' for e in events), 7)

    def test_training_material_is_labeled(self):
        self.assertIn('TRAINING SAMPLE', (self.root / 'Masks' / 'README-TRAINING.txt').read_text())
        self.assertIn('not classroom captures', (self.root / 'Masks' / 'README-TRAINING.txt').read_text())
        self.assertIn('TRAINING WORKSPACE', (self.root / 'TRAINING-README.txt').read_text())
        self.assertIn('TRAINING WATCHER', (self.root / ws.WATCHER).read_text())
        self.assertIn('TRAINING ADAPTER', (self.root / ws.SPOTIFY).read_text())
        from PIL import Image
        with Image.open(self.root / 'Masks/runs' / ws.R4 / 'original.jpg') as image:
            self.assertEqual(image.size, (ws.WIDTH, ws.HEIGHT))
        # The watcher never starts SAM3 or the monitor.
        self.assertNotRegex((self.root / ws.WATCHER).read_text(), r'python|sam3_process|object_monitor\.py')

    def test_music_adapter_takes_the_real_commands(self):
        real = ast.parse((REPO / 'src/jarvis/music/jarvis_spotify.py').read_text())
        adapter_source = (self.root / ws.SPOTIFY).read_text()
        names = lambda tree: {node.args[0].value for node in ast.walk(tree) if isinstance(node, ast.Call)  # noqa: E731
                              and getattr(node.func, 'attr', '') == 'add_parser' and isinstance(node.args[0], ast.Constant)} | \
            {e.value for node in ast.walk(tree) if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple)
             for e in node.iter.elts if isinstance(e, ast.Constant)}
        self.assertEqual(names(ast.parse(adapter_source)), names(real))
        real_text = (REPO / 'src/jarvis/music/jarvis_spotify.py').read_text()
        for reply in ['Music paused.', 'Resuming music.', 'Spotify is not playing anything right now.']:
            self.assertIn(reply, real_text)
            self.assertIn(reply, adapter_source)
        with tempfile.TemporaryDirectory() as home:
            env = {'HOME': home, 'PATH': '/usr/bin:/bin'}
            run = lambda *a: subprocess.run([sys.executable, str(self.root / ws.SPOTIFY), *a], env=env,  # noqa: E731
                                            capture_output=True, text=True, timeout=20)
            played = run('play', 'Orbit', 'Lines', 'by', 'Glass', 'Signal')
            self.assertEqual(played.stdout.strip(), 'Playing Orbit Lines by Glass Signal.')
            self.assertIn('training adapter', played.stderr)
            self.assertEqual(run('now-playing').stdout.strip(), 'Spotify is playing Orbit Lines by Glass Signal.')
            self.assertEqual(run('pause').stdout.strip(), 'Music paused.')
            missing = run('play', 'nothing', 'here')
            self.assertEqual((missing.returncode, missing.stderr.strip().splitlines()[-1]), (1, 'I could not find nothing here on Spotify.'))
            state = lab.music_state(Path(home))
            self.assertEqual((state['state'], state['track']['name']), ('paused', 'Orbit Lines'))
            self.assertEqual([e['command'] for e in state['log']][:3], ['play Orbit Lines by Glass Signal', 'now-playing', 'pause'])

    def test_answers_come_from_the_copied_files(self):
        server_lines = (self.root / 'Jarvis-Web/backend/server.py').read_text().splitlines()
        reads = ws.change_report_reads()
        self.assertTrue(reads)
        for number in reads:
            self.assertIn('changes.json', server_lines[number - 1])
        app = (self.root / 'Jarvis-Web/frontend/app.js').read_text()
        start, request = app.index(f'function {ws.latest_function()}('), app.index("'/api/latest")
        self.assertLess(start, request)
        self.assertNotIn('function ', app[start + 9:request])


class CatalogTests(unittest.TestCase):
    def test_lab_missions_are_required_and_placed(self):
        order = [m['id'] for m in MISSIONS]
        self.assertEqual(order[:2], ['explore', 'linux-basics'])
        self.assertEqual(order[-2:], ['linux-practice', 'final'])
        self.assertEqual({t['lab'] for t in TASKS['linux-basics.root'][0]['tasks']}, {1, 2})
        self.assertEqual({t['lab'] for t in TASKS['linux-practice.open'][0]['tasks']}, {3, 4, 5, 6})
        for task in LAB_TASKS:
            self.assertIn(task['id'], REQUIRED_TASKS)

    def test_lessons_name_only_real_paths(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        ws.build(folder / 'home', 'Jarvis', '/home/learner/Jarvis')
        root = folder / 'home' / 'Jarvis'
        pattern = re.compile(r"(?<![\w/.~-])((?:src|bin|Jarvis-Web|Masks|labs|object_monitor|systemd)/[\w./-]*\w)")
        for task in LAB_TASKS:
            text = ' '.join([task['goal'], task['instruction'], task.get('example', ''), *task['hints']])
            for path in pattern.findall(text.replace('{project}/', '')):
                if path == 'object_monitor/object_monitor/object_monitor.py' or '*' in path:
                    continue
                self.assertTrue((root / path).exists() or any(root.glob(path + '*')), (task['id'], path))
            for name in ('goal', 'instruction', 'example'):
                self.assertNotIn('object_monitor/object_monitor/object_monitor.py', task.get(name, ''), task['id'])
                self.assertNotIn('~/Jarvis-Web', task.get(name, ''), task['id'])
            cwd = task.get('check', {}).get('cwd')
            if cwd is not None:
                self.assertTrue((root / cwd).is_dir(), (task['id'], cwd))
        # The lessons never present a made-up "play" program as Bash.
        for task in LAB_TASKS:
            self.assertNotRegex(task.get('example', ''), r'(?m)^play ')

    def test_lab_text_uses_the_configured_project(self):
        temporary_settings(self)
        with patch.object(lab, 'CONFIG', lab.Config(root=tempfile.gettempdir(), project='/home/toby/Jarvis')):
            client = TestClient(server.app)
            client.get('/onboarding')
            catalog = client.get('/api/onboarding/missions').json()
        root = next(t for m in catalog['missions'] for t in m['tasks'] if t['id'] == 'linux-basics.root')
        self.assertIn('/home/toby/Jarvis', root['instruction'])
        self.assertNotIn('{project}', json.dumps(catalog))
        for bad in ['/root/Jarvis', '/home/../etc', '/home/toby', 'relative/Jarvis', '/home/Toby/Jarvis']:
            with self.assertRaises(ValueError, msg=bad):
                lab.Config(root=tempfile.gettempdir(), project=bad)

    def test_every_example_command_is_explained_on_first_use(self):
        import onboarding_missions as catalog
        self.assertEqual(catalog.example_commands("cd x\ngrep -nE 'a|b' f | wc -l"), ['cd', 'grep', 'wc'])
        seen = set()
        for task in LAB_TASKS:
            terms = [term for term, _ in task.get('commands', [])]
            self.assertFalse(seen & set(terms), task['id'])  # explained once, where first used
            seen.update(terms)
        # The validator rejects an example that uses a command nobody explained,
        # or one that only works from a folder it doesn't name.
        for change in ({'example': 'cd {project}\nsort x', 'commands': []},
                       {'example': 'cat changes.json', 'start': None}):
            broken = json.loads(json.dumps(MISSIONS))
            task = next(t for m in broken for t in m['tasks'] if t['id'] == 'linux-practice.report')
            task.update(change)
            with patch.object(catalog, 'MISSIONS', broken), self.assertRaises(AssertionError):
                catalog.validate_catalog()

    def test_new_commands_and_start_folders_reach_the_page(self):
        temporary_settings(self)
        client = TestClient(server.app)
        client.get('/onboarding')
        tasks = {t['id']: t for m in client.get('/api/onboarding/missions').json()['missions'] for t in m['tasks']}
        self.assertEqual(tasks['linux-basics.root']['start'], '/home/learner')
        self.assertEqual(tasks['linux-basics.relative']['start'], '/home/learner/Jarvis/Jarvis-Web/frontend')
        self.assertEqual(tasks['linux-basics.root']['commands'][0][0], 'pwd')
        self.assertTrue(tasks['linux-practice.report']['example'].startswith('cd /home/learner/Jarvis/Masks/latest\n'))
        self.assertEqual(tasks['linux-practice.messages']['example_kind'], 'python')

    def test_hidden_reports_differ_and_follow_the_monitor_format(self):
        reports = lab.hidden_reports(random.Random(1))
        counts = [len(r['changes']) for _, r in reports]
        self.assertEqual(counts, [ws.CHANGE_COUNT, 0, 2, 3])
        self.assertNotEqual(lab.hidden_reports(random.Random(2))[2][1], reports[2][1])


def sandbox_reason():
    folder = tempfile.mkdtemp(prefix='lab-probe-')
    try:
        return lab.probe(lab.Config(root=folder))
    finally:
        shutil.rmtree(folder, ignore_errors=True)


AVAILABLE, REASON = sandbox_reason()


@unittest.skipUnless(AVAILABLE, f'Linux Lab sandbox unavailable here: {REASON}')
class SandboxTests(unittest.TestCase):
    """Real bubblewrap shells. Each test gets its own lab folder."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='lab-test-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        lab.configure(root=self.folder)
        self.addCleanup(lab.stop_all)

    def shell(self, key=KEY):
        session = lab.start(key)
        self.wait_for(session, b'$ ')
        return session

    def wait_for(self, session, marker, start=0, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            data, _, _ = session.read_from(start)
            if marker in data:
                return data.decode(errors='replace')
            time.sleep(0.05)
        self.fail(f'{marker!r} not seen; alive={session.alive} exit={session.process.poll()} '
                  f'output was {session.read_from(start)[0][-800:]!r}')

    def run_line(self, session, command):
        """Type a command, wait until it finishes, and return what it printed."""
        tag = f'__done_{random.randrange(10 ** 9)}__'
        _, start, _ = session.read_from(0)
        session.write(f'{command}; echo {tag[:6]}""{tag[6:]}\n'.encode())
        output = self.wait_for(session, tag.encode() + b'\r\n', start)
        output = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', output).replace('\r', '')
        return output.split('\n', 1)[1].rsplit(tag, 1)[0]

    def task(self, task_id):
        return TASKS[task_id][1]

    def test_shell_is_isolated_and_limited(self):
        session = self.shell()
        out = self.run_line(session, 'python3 -c "import socket; s=socket.socket(); s.settimeout(2); print(s.connect_ex((\'1.1.1.1\', 80)))"')
        self.assertNotEqual(out.strip().splitlines()[-1], '0')
        self.assertEqual(self.run_line(session, 'command ls /home').split(), ['learner'])
        self.assertIn('Read-only', self.run_line(session, 'touch /usr/x 2>&1'))
        self.assertIn('No such file', self.run_line(session, f'ls {REPO} 2>&1'))
        self.assertIn('No such file', self.run_line(session, 'ls /run /sys 2>&1'))
        self.assertEqual(self.run_line(session, 'ulimit -f').strip(), '16384')
        self.assertEqual(self.run_line(session, 'echo $JARVIS_HOME').strip(), '/home/learner/Jarvis')
        processes = self.run_line(session, 'ps -e --no-headers | wc -l').strip()
        self.assertLess(int(processes), 12)
        self.assertEqual(self.run_line(session, 'command -v play || echo none').strip(), 'none')
        # Normal errors reach the learner.
        self.assertIn('command not found', self.run_line(session, 'play song 2>&1'))

    def test_current_folder_is_checked_however_you_got_there(self):
        frontend = self.task('linux-basics.frontend')
        session = self.shell()
        self.assertIn('Your terminal is in /home/learner.', lab.check(frontend, KEY, {})[1])
        self.run_line(session, 'cd Jarvis')
        self.run_line(session, 'cd Jarvis-Web/frontend')
        self.assertTrue(lab.check(frontend, KEY, {})[0])
        self.run_line(session, 'cd /tmp')
        self.assertFalse(lab.check(frontend, KEY, {})[0])
        self.run_line(session, 'cd /home/learner/Jarvis/Jarvis-Web/backend/../frontend')
        self.assertTrue(lab.check(frontend, KEY, {})[0])
        relative = self.task('linux-basics.relative')
        self.run_line(session, 'cd ../backend')
        passed, _, fields = lab.check(relative, KEY, {'absolute': 'Jarvis-Web/backend'})
        self.assertEqual((passed, fields[0]['status']), (False, 'try_again'))
        self.assertTrue(lab.check(relative, KEY, {'absolute': '/home/learner/Jarvis/Jarvis-Web/backend/'})[0])
        # The latest capture folder, reached through the Masks/latest link.
        self.run_line(session, 'cd ~/Jarvis/Masks/latest')
        self.assertTrue(lab.check(self.task('linux-practice.open'), KEY, {'masks': 'raw_masks'})[0])

    def test_the_page_is_told_the_folder_pwd_prints(self):
        session = self.shell()
        self.run_line(session, 'cd ~/Jarvis/Masks/latest/raw_masks')
        output = session.read_from(0)[0].decode(errors='replace')
        self.assertIn('\x1b]7;file://jarvis-lab/home/learner/Jarvis/Masks/latest/raw_masks\x07', output)
        # Feedback names the folder as the prompt does, not the resolved run folder.
        message = lab.check(self.task('linux-practice.open'), KEY, {'masks': 'raw_masks'})[1]
        self.assertIn('Your terminal is in /home/learner/Jarvis/Masks/latest/raw_masks.', message)
        # A forged ~/.lab/cwd that is not the real folder is never shown.
        self.run_line(session, 'cd ~/Jarvis/labs')
        (lab.workspace(KEY) / '.lab' / 'cwd').write_text('/home/learner/Jarvis/Jarvis-Web/frontend\n')
        message = lab.check(self.task('linux-basics.frontend'), KEY, {})[1]
        self.assertIn('Your terminal is in /home/learner/Jarvis/labs.', message)

    def test_examples_work_from_wherever_the_learner_is(self):
        """Each example runs from an unrelated folder (or from its stated start folder)."""
        session = self.shell()
        expected_failures = {'python3 report_summary.py',  # the lesson: Python stops on the bug
                             'type play'}                   # the lesson: there is no play program
        for task in LAB_TASKS:
            if not task.get('example') or task.get('example_kind') == 'python':
                continue
            with self.subTest(task=task['id']):
                start = lab.render(task['start']) if task.get('start') else '/tmp'
                self.run_line(session, f'cd {start}')
                for line in lab.render(task['example']).splitlines():
                    if line.startswith('nano '):
                        self.assertEqual(self.run_line(session, f'test -f {line[5:]} && echo here').strip(), 'here')
                        continue
                    # Output goes to a file, so less prints instead of waiting for keys.
                    status = self.run_line(session, f'{line} >/tmp/out 2>&1; echo "rc=$?"').strip()
                    detail = self.run_line(session, 'head -c 400 /tmp/out')
                    if line in expected_failures:
                        self.assertNotEqual(status, 'rc=0', (line, detail))
                    else:
                        self.assertEqual(status, 'rc=0', (line, detail))
                        self.assertNotIn('No such file', detail, line)
        # The navigation examples end where their activity asks to be.
        for task_id in ('linux-basics.root', 'linux-basics.relative'):
            task = self.task(task_id)
            self.run_line(session, f'cd {lab.render(task["start"])}')
            for line in lab.render(task['example']).splitlines():
                self.run_line(session, line)
            self.assertNotIn('Your terminal is in', lab.check(task, KEY, {'absolute': '/home/learner/Jarvis/Jarvis-Web/backend'})[1])

    def test_the_lab_script_runs_from_any_folder_once_fixed(self):
        session = self.shell()
        script = lab.workspace(KEY) / 'Jarvis' / ws.SCRIPT
        script.write_text(script.read_text().replace('as report_file\n', 'as report_file:\n'))
        for folder, command in (('~/Jarvis/labs', 'python3 report_summary.py'), ('~/Jarvis', 'python3 labs/report_summary.py'),
                                ('~', 'python3 Jarvis/labs/report_summary.py')):
            self.run_line(session, f'cd {folder}')
            self.assertEqual(self.run_line(session, command).strip().splitlines()[0], f'{ws.CHANGE_COUNT} events', folder)

    def test_answers_need_the_prompt_back_and_real_values(self):
        session = self.shell()
        less = self.task('linux-basics.less')
        session.write(b'less ~/Jarvis/Jarvis-Web/frontend/app.js\n')
        time.sleep(1.0)
        passed, message, _ = lab.check(less, KEY, {'function': ws.latest_function()})
        self.assertFalse(passed)
        self.assertIn('press q', message)
        session.write(b'q')
        time.sleep(0.5)
        self.assertTrue(lab.check(less, KEY, {'function': ws.latest_function() + '()'})[0])
        self.assertFalse(lab.check(less, KEY, {'function': 'renderSelectedChanges'})[0])
        find = self.task('linux-basics.find')
        self.assertTrue(lab.check(find, KEY, {'path': './src/jarvis/vision/object_monitor.py'})[0])
        old = lab.check(find, KEY, {'path': './object_monitor/backups/object_monitor.py'})
        self.assertIn('old backup', old[1])
        grep = self.task('linux-basics.grep')
        self.assertTrue(lab.check(grep, KEY, {'line': str(ws.change_report_reads()[0])})[0])
        self.assertFalse(lab.check(grep, KEY, {'line': '1'})[0])
        report = self.task('linux-practice.report')
        self.assertFalse(lab.check(report, KEY, {'returned': 'chair_2', 'new': '9'})[0])  # every change, not new objects
        self.assertTrue(lab.check(report, KEY, {'returned': 'CHAIR_2', 'new': '7'})[0])
        previous = self.task('linux-practice.previous')
        self.assertFalse(lab.check(previous, KEY, {'previous': ws.R3, 'why': 'unfinished'})[0])
        self.assertTrue(lab.check(previous, KEY, {'previous': ws.R2, 'why': 'unfinished'})[0])

    def test_watcher_pid_is_read_from_the_sandbox(self):
        session = self.shell()
        out = self.run_line(session, "pgrep -af 'run_sam.sh|sam3_process.py|object_monitor.py'")
        lines = [line for line in out.strip().splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, out)
        pid, command = lines[0].split(' ', 1)
        self.assertIn('labs/training-watcher/run_sam.sh', command)
        processes = self.task('linux-practice.processes')
        self.assertTrue(lab.check(processes, KEY, {'pid': pid, 'meaning': 'waiting'})[0])
        self.assertFalse(lab.check(processes, KEY, {'pid': str(int(pid) + 1), 'meaning': 'waiting'})[0])
        self.assertEqual(self.run_line(session, 'find ~/Jarvis/Masks/runs -name changes.json -print | wc -l').strip(), '3')

    def test_programs_are_judged_by_behavior_on_hidden_reports(self):
        lab.ensure_workspace(KEY)
        script = lab.workspace(KEY) / 'Jarvis' / ws.SCRIPT
        starter = script.read_text()
        fixed = starter.replace('as report_file\n', 'as report_file:\n')
        complete = fixed.replace('print("DEBUG: delete this line")\n', '') + 'for change in changes:\n    print(change["message"])\n'
        hard = 'print("9 events")\n' + ''.join(f'print({c["message"]!r})\n' for c in ws.REPORTS[ws.R4]['changes'])
        cases = [
            ('fix', starter, False, 'SyntaxError'),
            ('fix', fixed, True, ''),
            ('messages', fixed, False, 'Ctrl+K'),
            ('messages', complete, True, ''),
            ('messages', hard, False, '“0 events”'),
            ('messages', 'import sys\nsys.exit(3)\n', False, 'exit status'),
            ('fix', 'while True:\n    pass\n', False, 'still running'),
            ('messages', complete + 'print("extra")\n', False, 'extra lines'),
        ]
        for mode, text, passed, words in cases:
            with self.subTest(mode=mode, words=words):
                script.write_text(text)
                result = lab.check(self.task('linux-practice.fix' if mode == 'fix' else 'linux-practice.messages'), KEY, {})
                self.assertEqual(result[0], passed, result)
                self.assertIn(words, result[1])
        # A program that reads anything outside its sandbox finds nothing there.
        script.write_text(f'import os\nprint(len(os.listdir("/home")), "events")\nprint(os.path.exists("{REPO}"))\n')
        output = lab.run_program(script.read_bytes(), ws.report(ws.R4))
        self.assertEqual(output['out'].split(), ['1', 'events', 'False'])

    def test_files_history_and_folder_persist_and_reset_restores(self):
        client, key = self.client()
        session = self.shell(key)
        self.run_line(session, 'cd ~/Jarvis/labs && echo practice > notes.txt')
        lab.stop(key)
        session = self.shell(key)
        self.assertEqual(self.run_line(session, 'pwd').strip(), '/home/learner/Jarvis/labs')
        self.assertEqual(self.run_line(session, 'cat notes.txt').strip(), 'practice')
        self.assertIn('echo practice > notes.txt', self.run_line(session, 'cat ~/.bash_history'))
        self.assertEqual(client.post('/api/onboarding/lab/reset').status_code, 200)
        self.assertFalse(session.alive)
        self.assertFalse((lab.workspace(key) / 'Jarvis/labs/notes.txt').exists())
        self.assertIn('as report_file\n', (lab.workspace(key) / 'Jarvis' / ws.SCRIPT).read_text())

    def test_a_restarted_shell_keeps_its_own_output(self):
        """A closed terminal's reader must never take the next terminal's output."""
        for _ in range(6):
            session = self.shell()
            session.write(b'echo bye\n')
            lab.stop(KEY)
            self.assertFalse(session.write(b'x'))
        session = self.shell()
        self.assertEqual(self.run_line(session, 'echo still-mine').strip(), 'still-mine')

    def test_a_shell_outlives_the_request_thread_that_started_it(self):
        """Web requests run on pooled threads that end when idle; bwrap --die-with-parent
        follows the starting thread, so a shell must not be started from that thread."""
        started = {}

        def request():
            started['session'] = lab.start(KEY)
            time.sleep(1)  # a worker thread outlives the start, then is retired
        worker = threading.Thread(target=request)
        worker.start()
        worker.join()
        time.sleep(1.5)
        session = started['session']
        self.assertTrue(session.alive)
        self.assertIsNone(session.process.poll())
        self.assertEqual(self.run_line(session, 'echo survived').strip(), 'survived')
        # Program checks start their sandboxes the same way.
        fixed = ws.STARTER.replace('as report_file\n', 'as report_file:\n').encode()
        report = lab.hidden_reports(random.Random(1))[0][1]
        result = {}

        def check():
            result['run'] = lab.run_program(fixed, report)
            time.sleep(0.5)
        checker = threading.Thread(target=check)
        checker.start()
        checker.join()
        self.assertEqual(result['run']['code'], 0, result['run'])
        self.assertTrue(result['run']['out'].startswith(f'{len(report["changes"])} events'))
        self.assertTrue(session.alive)

    def test_music_check_reads_the_adapter_log_safely(self):
        session = self.shell()
        music = self.task('linux-practice.music')
        self.assertIn('no record', lab.check(music, KEY, {})[1])
        self.run_line(session, 'cd ~/Jarvis && python3 src/jarvis/music/jarvis_spotify.py play Orbit Lines')
        self.assertIn('Now pause', lab.check(music, KEY, {})[1])
        self.run_line(session, 'python3 src/jarvis/music/jarvis_spotify.py pause')
        self.assertTrue(lab.check(music, KEY, {})[0])
        # A link to a server file is never followed.
        self.run_line(session, 'ln -sf /etc/hostname ~/.lab/music.json')
        self.assertEqual(lab.music_state(lab.workspace(KEY)), {'state': 'stopped', 'track': None, 'log': []})
        self.assertIsNone(lab.safe_read(lab.workspace(KEY), '.lab/music.json'))
        self.assertIsNone(lab.safe_read(lab.workspace(KEY), '../../etc/passwd'))

    def test_idle_full_and_crowded_shells_are_stopped(self):
        session = self.shell()
        lab.reap(now=time.monotonic() + lab.IDLE_SECONDS + 1)
        self.assertFalse(session.alive)
        self.assertIn(b'without typing', session.read_from(0)[0])
        session = self.shell()
        with patch.object(lab, 'WORKSPACE_BYTES', 1024):
            lab.reap()
        self.assertFalse(session.alive)
        self.assertIn(b'over its 64 MB', session.read_from(0)[0])
        lab.configure(root=self.folder, max_sessions=1)
        first = self.shell('b' * 64)
        first.readers = 1  # shown in a browser: never taken
        first.unwatched_since -= lab.UNWATCHED_SECONDS + 1
        with self.assertRaises(Exception) as caught:
            lab.start('c' * 64)
        self.assertEqual(getattr(caught.exception, 'status_code', None), 503)
        first.readers = 0  # its tab closed a moment ago: still kept
        first.unwatched_since = time.monotonic()
        with self.assertRaises(Exception):
            lab.start('c' * 64)
        # Shown in no browser for longer: a new learner gets its place; files stay.
        first.unwatched_since -= lab.UNWATCHED_SECONDS + 1
        second = lab.start('c' * 64)
        self.assertTrue(second.alive)
        self.assertFalse(first.alive)
        self.assertIn(b'make room', first.read_from(0)[0])
        self.assertTrue(lab.workspace('b' * 64).is_dir())

    def client(self):
        """A browser with a training record, and that record's key."""
        temporary_settings(self)
        client = TestClient(server.app)
        client.get('/onboarding')
        return client, onboarding.record_id(client.cookies.get(onboarding.COOKIE))

    def test_terminal_api_streams_and_accepts_keys(self):
        client, key = self.client()
        self.assertTrue(client.get('/api/onboarding/lab/status').json()['available'])
        started = client.post('/api/onboarding/lab/start', json={'cols': 90, 'rows': 24}).json()
        session = started['session']
        self.assertTrue(started['running'])
        self.assertEqual(client.post('/api/onboarding/lab/start', json={}).json()['session'], session)
        self.wait_for(lab.live(key), b'$ ')
        ok = client.post('/api/onboarding/lab/input', json={'session': session, 'data': 'echo st""ream-ok\r'})
        self.assertEqual(ok.status_code, 200)
        self.wait_for(lab.live(key), b'stream-ok\r\n')
        with patch.object(lab, 'STREAM_SECONDS', 1):
            with client.stream('GET', f'/api/onboarding/lab/stream?session={session}&offset=0') as response:
                self.assertEqual(response.headers['x-lab-offset'], '0')
                body = b''.join(response.iter_bytes())
        self.assertIn(b'stream-ok', body)
        self.assertEqual(client.post('/api/onboarding/lab/input', json={'session': 'other', 'data': 'x'}).status_code, 409)
        self.assertEqual(client.post('/api/onboarding/lab/resize', json={'session': session, 'cols': 120, 'rows': 30}).status_code, 200)
        self.assertEqual(client.post('/api/onboarding/lab/input', json={'session': session, 'data': 'x'},
                                     headers={'Sec-Fetch-Site': 'cross-site'}).status_code, 403)
        stranger = TestClient(server.app)
        self.assertEqual(stranger.get('/api/onboarding/lab/status').status_code, 403)
        self.assertEqual(client.get('/api/onboarding/lab/music').json()['state'], 'stopped')

    def test_attempts_go_through_the_journey(self):
        client, key = self.client()
        onboarding.settings().store.update_progress(key, lambda p: p['completed'].update(
            {t['id']: 'x' for t in MISSIONS[0]['tasks']}))
        root = client.post('/api/onboarding/tasks/linux-basics.root/attempt', json={}).json()
        self.assertIn('Start the terminal', root['message'])
        client.post('/api/onboarding/lab/start', json={})
        self.wait_for(lab.live(key), b'$ ')
        lab.live(key).write(b'cd ~/Jarvis\n')
        time.sleep(0.6)
        done = client.post('/api/onboarding/tasks/linux-basics.root/attempt', json={}).json()
        self.assertEqual((done['status'], done['task_completed']), ('completed', True))



class UnavailableTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='lab-off-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        lab.configure(root=self.folder, enabled=False)
        self.addCleanup(lab.configure)

    def test_lab_explains_itself_and_never_falls_back(self):
        ok, reason = lab.availability()
        self.assertFalse(ok)
        self.assertIn('turned off', reason)
        with patch.object(subprocess, 'Popen', side_effect=AssertionError('no shell without the sandbox')):
            with self.assertRaises(Exception) as caught:
                lab.start(KEY)
            self.assertEqual(caught.exception.status_code, 503)
            passed, message, _ = lab.check(TASKS['linux-basics.root'][1], KEY, {})
        self.assertFalse(passed)
        self.assertIn('can’t be checked here', message)
        # Questions that need no terminal still work.
        self.assertTrue(lab.check(TASKS['linux-practice.pipeline'][1], KEY, {'fails': 'skipped'})[0])

    def test_missing_bubblewrap_is_reported(self):
        with patch.object(shutil, 'which', lambda name: None if name == 'bwrap' else '/usr/bin/' + name):
            self.assertIn('bubblewrap', lab.probe(lab.Config(root=self.folder))[1])


if __name__ == '__main__':
    unittest.main()
