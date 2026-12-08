"""Onboarding gate, progress, and grading checks with temporary state only.

No camera, speaker, Spotify, shell command, or saved capture is used: hardware
and subprocess entry points are replaced with failing stubs where relevant.
"""
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'backend'))
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location('onboarding_test_server', HERE.parent / 'backend' / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

import onboarding  # noqa: E402
import onboarding_admin  # noqa: E402
import onboarding_fixtures as fixtures  # noqa: E402
from onboarding_missions import MISSIONS, REQUIRED_TASKS, TASKS  # noqa: E402
from onboarding_store import Store  # noqa: E402
from onboarding_support import CLASS_CODE, SERVICE_TOKEN, temporary_settings  # noqa: E402

PROTECTED = ['/', '/static/index.html', '/static/./index.html', '/static/onboarding.html', '/api/latest',
             '/api/occupancy', '/api/capture-status', '/api/object-monitor', '/api/mask-categories',
             '/api/live/stream.mjpg', '/api/detections/run', '/api/overlay/run', '/runs/run/original.png',
             '/docs', '/openapi.json', '/future-route']
CANONICAL = {'spotify_play': lambda step: f"play {step['song']['title']}", 'spotify_pause': lambda step: 'stop the music'}


def solve(client, task_id):
    """Complete one task through the public API, as a learner would."""
    _, task = TASKS[task_id]
    url = f'/api/onboarding/tasks/{task_id}'
    if task['kind'] == 'command':
        result = None
        for step in task['steps']:
            result = client.post(url + '/attempt', json={'command': CANONICAL[step['intent']](step)}).json()
        return result
    if task['kind'] == 'archive':
        expect = task['expect']
        if expect.get('filter'):
            client.post(url + '/sandbox', json={'action': 'filter', 'enabled': True})
        if 'capture' in expect:
            client.post(url + '/sandbox', json={'action': 'open', 'capture': expect['capture']})
        if expect.get('view'):
            client.post(url + '/sandbox', json={'action': 'view', 'view': expect['view']})
        if 'detection' in expect:
            detection = fixtures.detection_by_label(expect['capture'], expect['detection'])
            client.post(url + '/sandbox', json={'action': 'select', 'detection': detection['id']})
    return client.post(url + '/attempt', json={'answers': task.get('answers', {})}).json()


def solve_missions(client, count=None):
    for mission in MISSIONS[:count]:
        for task in mission['tasks']:
            result = solve(client, task['id'])
            assert result['status'] == 'completed', (task['id'], result)


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.config = temporary_settings(self)
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        # Empty archive and monitor folders: training must never write to them.
        self.runs, self.monitor = root / 'Masks' / 'runs', root / 'object_monitor'
        self.runs.mkdir(parents=True)
        self.monitor.mkdir()
        for name, value in [('RUNS_DIR', self.runs), ('MONITOR_DIR', self.monitor), ('SAM3_SOURCE', root / 'absent.py')]:
            patcher = patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def learner(self, name='ada', password='correct-horse'):
        client = TestClient(server.app)
        response = client.post('/api/auth/register', json={'username': name, 'password': password, 'enrollment_code': CLASS_CODE})
        self.assertEqual(response.status_code, 201, response.text)
        return client

    def missions(self, client):
        return client.get('/api/onboarding/missions').json()

    # ------------------------------------------------------------------ access
    def test_anonymous_visitors_reach_only_login_and_static_assets(self):
        client = TestClient(server.app)
        for path in PROTECTED:
            with self.subTest(path=path):
                response = client.get(path, follow_redirects=False)
                if path.startswith(('/api/', '/runs/')):
                    self.assertEqual(response.status_code, 401)
                    self.assertNotIn('runs', response.json())
                else:
                    self.assertEqual(response.status_code, 303)
                    self.assertTrue(response.headers['location'].startswith('/login'))
        for path in ['/api/onboarding/missions', '/api/onboarding/fixtures/T-100.svg', '/api/onboarding/captures/T-100']:
            self.assertEqual(client.get(path).status_code, 401)
        self.assertEqual(client.get('/onboarding', follow_redirects=False).headers['location'], '/login?next=/onboarding')
        self.assertIn('Sign in to start training', client.get('/login').text)
        for asset in ['/static/style.css', '/static/onboarding.css', '/static/login.js', '/static/onboarding.js']:
            self.assertEqual(client.get(asset).status_code, 200, asset)

    def test_signed_in_learner_cannot_bypass_onboarding(self):
        client = self.learner()
        for path in PROTECTED:
            with self.subTest(path=path):
                response = client.get(path, follow_redirects=False)
                if path.startswith(('/api/', '/runs/')):
                    self.assertEqual(response.status_code, 403)
                else:
                    self.assertEqual((response.status_code, response.headers['location']), (303, '/onboarding'))
        self.assertEqual(client.get('/onboarding').status_code, 200)
        self.assertEqual(client.get('/api/onboarding/missions').status_code, 200)
        self.assertEqual(client.get('/login', follow_redirects=False).headers['location'], '/onboarding')

    def test_access_levels_normalize_paths(self):
        cases = {'/static/../api/latest': 'unlocked', '//static/index.html': 'unlocked', '/static/x/../index.html': 'unlocked',
                 '/static/INDEX.HTML': 'unlocked', '/static/app.js': 'public', '/api/onboarding/../latest': 'unlocked',
                 '/api/onboardingx': 'unlocked', '/api/onboarding/missions': 'session', '/login': 'public', '': 'unlocked'}
        for path, level in cases.items():
            with self.subTest(path=path):
                self.assertEqual(onboarding.access_level(path), level)

    def test_forged_flags_cookies_and_storage_cannot_unlock(self):
        client = self.learner()
        # Browser storage, cookies, or client-sent completion flags have no authority.
        client.cookies.set('jarvis_onboarding_complete', 'true')
        client.cookies.set('unlocked', '1')
        forged = {'answers': {}, 'completed': True, 'status': 'completed', 'task_completed': True, 'unlocked': True}
        for task_id in REQUIRED_TASKS[:2]:
            result = client.post(f'/api/onboarding/tasks/{task_id}/attempt', json=forged).json()
            self.assertEqual(result['status'], 'try_again')
            self.assertFalse(result['task_completed'])
        self.assertEqual(client.post('/api/onboarding/missions', json={'unlocked': True}).status_code, 405)
        self.assertEqual(client.get('/api/latest', headers={'X-Onboarding-Complete': 'true'}).status_code, 403)
        self.assertEqual(self.missions(client)['progress']['completed_tasks'], 0)
        stranger = TestClient(server.app)
        stranger.cookies.set(onboarding.COOKIE, 'forged-session-token')
        self.assertEqual(stranger.get('/api/latest').status_code, 401)

    def test_answer_keys_never_reach_the_browser(self):
        client = self.learner()
        keys = set()

        def walk(value):
            if isinstance(value, dict):
                keys.update(value)
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
        walk(self.missions(client))
        self.assertFalse(keys & {'answers', 'expect', 'steps', 'feedback'}, keys)
        # The correct choice for every question is absent from the payload.
        payload = json.dumps(self.missions(client))
        self.assertNotIn('"intent"', payload)
        task = self.missions(client)['missions'][0]['tasks'][0]
        self.assertEqual(task['hints'], [])
        self.assertEqual(task['hint_total'], len(TASKS[task['id']][1]['hints']))

    # ----------------------------------------------------------------- grading
    def test_incorrect_answers_and_opened_hints_do_not_complete_tasks(self):
        client = self.learner()
        wrong = client.post('/api/onboarding/tasks/meet-jarvis.practice/attempt',
                            json={'answers': {'projector': 'saved', 'morning': 'live'}}).json()
        self.assertEqual(wrong['status'], 'try_again')
        self.assertEqual({f['status'] for f in wrong['fields']}, {'try_again'})
        self.assertIn('live view', wrong['fields'][0]['message'].lower())
        partial = client.post('/api/onboarding/tasks/meet-jarvis.practice/attempt', json={'answers': {'projector': 'live'}}).json()
        self.assertEqual([f['status'] for f in partial['fields']], ['correct', 'missing'])
        invalid = client.post('/api/onboarding/tasks/meet-jarvis.practice/attempt', json={'answers': {'projector': 'anything', 'morning': 'saved; drop'}}).json()
        self.assertFalse(invalid['task_completed'])
        for _ in range(5):
            hints = client.post('/api/onboarding/tasks/meet-jarvis.practice/hint').json()
        self.assertEqual(len(hints['hints']), len(TASKS['meet-jarvis.practice'][1]['hints']))
        self.assertFalse(hints['more'])
        mission = self.missions(client)['missions'][0]
        self.assertFalse(mission['tasks'][0]['completed'])
        self.assertEqual(mission['status'], 'current')
        right = client.post('/api/onboarding/tasks/meet-jarvis.practice/attempt',
                            json={'answers': {'projector': 'live', 'morning': 'saved'}}).json()
        self.assertEqual(right['status'], 'completed')
        self.assertTrue(self.missions(client)['missions'][0]['tasks'][0]['completed'])

    def test_later_missions_stay_locked_until_earlier_ones_pass(self):
        client = self.learner()
        self.assertEqual(client.post('/api/onboarding/tasks/music-commands.practice/attempt', json={'command': 'play Neon Harbor'}).status_code, 409)
        self.assertEqual(client.post('/api/onboarding/tasks/final-mission.music/hint').status_code, 409)
        self.assertEqual(client.post('/api/onboarding/tasks/unknown/attempt', json={}).status_code, 404)
        solve_missions(client, 1)
        statuses = [m['status'] for m in self.missions(client)['missions']]
        self.assertEqual(statuses, ['completed', 'current', 'locked', 'locked', 'locked', 'locked'])

    def test_command_sequence_requires_correct_order_and_arguments(self):
        client = self.learner()
        solve_missions(client, 1)
        url = '/api/onboarding/tasks/music-commands.challenge/attempt'
        solve(client, 'music-commands.practice')
        early_stop = client.post(url, json={'command': 'stop the music'}).json()
        self.assertEqual(early_stop['status'], 'try_again')
        wrong_song = client.post(url, json={'command': 'play Neon Harbor'}).json()
        self.assertIn('“neon harbor”', wrong_song['message'])
        first = client.post(url, json={'command': 'Hey Jarvis, play the song Orbit Lines by Glass Signal!'}).json()
        self.assertEqual((first['status'], first['step']), ('in_progress', 1))
        self.assertTrue(first['reply'].startswith('[TRAINING SIMULATION]'))
        self.assertFalse(first['task_completed'])
        self.assertIn('cancel', client.post(url, json={'command': 'Jarvis stop'}).json()['message'])
        done = client.post(url, json={'command': 'PAUSE THE MUSIC'}).json()
        self.assertEqual(done['status'], 'completed')
        self.assertTrue(done['mission_completed'])

    def test_archive_tasks_validate_the_sandbox_actions(self):
        client = self.learner()
        solve_missions(client, 2)
        task = '/api/onboarding/tasks/images-detections'
        nothing = client.post(task + '.practice/attempt', json={}).json()
        self.assertIn('Open a capture', nothing['message'])
        client.post(task + '.practice/sandbox', json={'action': 'open', 'capture': 'T-100'})
        client.post(task + '.practice/sandbox', json={'action': 'view', 'view': 'overlay'})
        self.assertIn('not the one', client.post(task + '.practice/attempt', json={}).json()['message'])
        client.post(task + '.practice/sandbox', json={'action': 'open', 'capture': 'T-101'})
        client.post(task + '.practice/sandbox', json={'action': 'view', 'view': 'photo'})
        self.assertIn('Detection overlay', client.post(task + '.practice/attempt', json={}).json()['message'])
        client.post(task + '.practice/sandbox', json={'action': 'view', 'view': 'overlay'})
        self.assertEqual(client.post(task + '.practice/attempt', json={}).json()['status'], 'completed')
        # Clicking the picture uses the same hit test as the dashboard.
        state = client.post(task + '.challenge/sandbox', json={'action': 'open', 'capture': 'T-102'}).json()
        self.assertEqual(state['detection'], None)
        right_phone = fixtures.SPOT['right_phone']
        state = client.post(task + '.challenge/sandbox', json={'action': 'hit', 'x': right_phone[0] + 4, 'y': right_phone[1] + 4}).json()
        self.assertEqual(state['detection']['category'] + ' ' + str(state['detection']['number']), 'phone 1')
        self.assertIn('Phone 1 is selected', client.post(task + '.challenge/attempt', json={}).json()['message'])
        empty = client.post(task + '.challenge/sandbox', json={'action': 'hit', 'x': 600, 'y': 20}).json()
        self.assertIn('No detection', empty['message'])
        self.assertEqual(client.post(task + '.challenge/sandbox', json={'action': 'open', 'capture': 'T-999'}).status_code, 400)
        self.assertEqual(client.post(task + '.challenge/sandbox', json={'action': 'select', 'detection': 63}).status_code, 400)
        self.assertEqual(solve(client, 'images-detections.challenge')['status'], 'completed')

    def test_changes_filter_matches_the_dashboard_rule(self):
        client = self.learner()
        solve_missions(client, 4)
        url = '/api/onboarding/tasks/changes-filter.challenge'
        state = client.post(url + '/sandbox', json={'action': 'filter', 'enabled': True}).json()
        self.assertEqual(state['shown'], 3)
        self.assertEqual([c['id'] for c in state['captures']], ['T-203', 'T-205', 'T-206'])
        self.assertEqual(client.post(url + '/sandbox', json={'action': 'open', 'capture': 'T-202'}).status_code, 400)
        client.post(url + '/sandbox', json={'action': 'open', 'capture': 'T-205'})
        answers = {'event_type': 'object_returned', 'object': 'chair_2', 'meaning': 'relocated'}
        result = client.post(url + '/attempt', json={'answers': answers}).json()
        self.assertEqual(result['status'], 'try_again')
        self.assertIn('new object', result['fields'][2]['message'])
        client.post(url + '/sandbox', json={'action': 'filter', 'enabled': False})
        answers['meaning'] = 'redetected'
        self.assertIn('Captures with changes only', client.post(url + '/attempt', json={'answers': answers}).json()['message'])
        client.post(url + '/sandbox', json={'action': 'filter', 'enabled': True})
        self.assertEqual(client.post(url + '/attempt', json={'answers': answers}).json()['status'], 'completed')

    # ------------------------------------------------------- unlock and identity
    def test_all_missions_and_the_final_challenge_unlock_the_dashboard(self):
        client = self.learner()
        solve_missions(client, 5)
        for task in MISSIONS[-1]['tasks'][:-1]:
            solve(client, task['id'])
        self.assertFalse(self.missions(client)['progress']['unlocked'])
        self.assertEqual(client.get('/api/latest').status_code, 403)
        final = solve(client, MISSIONS[-1]['tasks'][-1]['id'])
        self.assertTrue(final['progress']['unlocked'])
        self.assertEqual(final['progress']['remaining'], [])
        # Existing dashboard pages and APIs work once unlocked.
        home = client.get('/')
        self.assertEqual(home.status_code, 200)
        self.assertIn('Room <span>Analysis</span>', home.text)
        self.assertIn('action="/logout"', home.text)
        self.assertEqual(client.get('/static/index.html').status_code, 200)
        latest = client.get('/api/latest?day=2026-12-07')
        self.assertEqual((latest.status_code, latest.json()['runs']), (200, []))
        self.assertTrue(client.get('/api/object-monitor').json()['recent_events'] == [])
        self.assertEqual(client.get('/api/mask-categories').status_code, 200)
        self.assertEqual(client.get('/login', follow_redirects=False).headers['location'], '/')
        # Lessons stay available for review, and reviewing does not relock.
        self.assertEqual(client.get('/onboarding').status_code, 200)
        self.assertEqual(client.post('/api/onboarding/tasks/meet-jarvis.practice/attempt', json={'answers': {}}).json()['status'], 'try_again')
        self.assertTrue(self.missions(client)['progress']['unlocked'])
        self.assertEqual(client.get('/api/latest').status_code, 200)

    def test_one_learners_progress_never_unlocks_another(self):
        ada, grace = self.learner('ada'), self.learner('grace')
        solve_missions(ada)
        self.assertEqual(ada.get('/', follow_redirects=False).status_code, 200)
        self.assertEqual(grace.get('/', follow_redirects=False).headers['location'], '/onboarding')
        self.assertEqual(grace.get('/api/latest').status_code, 403)
        self.assertEqual(self.missions(grace)['progress']['completed_tasks'], 0)
        self.assertEqual(self.missions(grace)['learner'], 'grace')

    def test_progress_survives_refresh_logout_and_server_restart(self):
        client = self.learner('ada', 'correct-horse')
        solve_missions(client, 2)
        before = self.missions(client)['progress']
        self.assertEqual(self.missions(client)['progress'], before)  # refresh
        self.assertEqual(client.post('/api/auth/logout').status_code, 200)
        self.assertEqual(client.get('/api/onboarding/missions').status_code, 401)
        # A new server process reads the same state file.
        onboarding.configure(store=Store(self.config.store.path), enrollment_code=CLASS_CODE)
        again = TestClient(server.app)
        self.assertEqual(again.post('/api/auth/login', json={'username': 'ADA', 'password': 'correct-horse'}).status_code, 200)
        self.assertEqual(self.missions(again)['progress'], before)
        self.assertEqual([m['status'] for m in self.missions(again)['missions']][:3], ['completed', 'completed', 'current'])

    def test_registration_and_login_rules(self):
        client = TestClient(server.app)
        register = lambda **body: client.post('/api/auth/register', json={'username': 'ada', 'password': 'correct-horse', 'enrollment_code': CLASS_CODE, **body})
        self.assertEqual(register(enrollment_code='wrong-code').status_code, 403)
        self.assertEqual(register(username='A').status_code, 400)
        self.assertEqual(register(username='../ada').status_code, 400)
        self.assertEqual(register(password='short').status_code, 400)
        created = register()
        self.assertEqual(created.status_code, 201)
        cookie = created.headers['set-cookie'].lower()
        self.assertIn('httponly', cookie)
        self.assertIn('samesite=lax', cookie)
        self.assertNotIn('correct-horse', self.config.store.path.read_text())
        self.assertEqual(register().status_code, 400)  # duplicate learner
        self.assertEqual(client.post('/api/auth/login', json={'username': 'ada', 'password': 'wrong'}).status_code, 401)
        self.assertEqual(client.post('/api/auth/login', json={'username': 'nobody', 'password': 'wrong'}).status_code, 401)
        for _ in range(10):
            client.post('/api/auth/login', json={'username': 'ada', 'password': 'wrong'})
        self.assertEqual(client.post('/api/auth/login', json={'username': 'ada', 'password': 'correct-horse'}).status_code, 429)
        onboarding.configure(store=self.config.store, enrollment_code='')
        self.assertEqual(register(username='grace').status_code, 503)
        self.assertFalse(client.get('/api/auth/session').json()['registration_open'])

    def test_sessions_expire_and_logout_form_clears_them(self):
        onboarding.configure(store=Store(self.config.store.path, session_seconds=60), enrollment_code=CLASS_CODE)
        client = self.learner()
        with patch('onboarding_store.time.time', return_value=10 ** 11):
            self.assertEqual(client.get('/api/onboarding/missions').status_code, 401)
        response = client.post('/logout', follow_redirects=False)
        self.assertEqual((response.status_code, response.headers['location']), (303, '/login'))
        self.assertEqual(client.get('/api/onboarding/missions').status_code, 401)

    def test_cross_site_writes_are_refused(self):
        client = self.learner()
        response = client.post('/api/onboarding/tasks/meet-jarvis.practice/attempt', json={'answers': {}},
                               headers={'Origin': 'https://attacker.example'})
        self.assertEqual(response.status_code, 403)
        same = client.post('/api/onboarding/tasks/meet-jarvis.practice/attempt', json={'answers': {}},
                           headers={'Origin': 'http://testserver'})
        self.assertEqual(same.status_code, 200)

    # --------------------------------------------------- service integrations
    def test_service_token_reads_only_room_answer_endpoints(self):
        onboarding.configure(store=self.config.store, enrollment_code=CLASS_CODE, service_token=SERVICE_TOKEN)
        client = TestClient(server.app)
        headers = {'X-Jarvis-Service-Token': SERVICE_TOKEN}
        with patch.object(server, 'capture_runtime', return_value={}):
            self.assertEqual(client.get('/api/occupancy', headers=headers).status_code, 200)
            self.assertEqual(client.get('/api/capture-status', headers=headers).status_code, 200)
            self.assertEqual(client.get('/api/capture-status', headers={'X-Jarvis-Service-Token': 'x' * 40}).status_code, 401)
        for path in ['/api/latest', '/api/object-monitor', '/runs/run/original.png', '/', '/api/onboarding/missions']:
            self.assertIn(client.get(path, headers=headers, follow_redirects=False).status_code, {401, 303}, path)
        onboarding.configure(store=self.config.store, enrollment_code=CLASS_CODE, service_token='too-short')
        self.assertEqual(client.get('/api/occupancy', headers={'X-Jarvis-Service-Token': 'too-short'}).status_code, 401)

    # -------------------------------------------------------- training sandbox
    def test_training_has_no_hardware_shell_or_archive_side_effects(self):
        stop = AssertionError('Training must not run commands or contact devices')
        with patch.object(subprocess, 'run', side_effect=stop), patch.object(subprocess, 'Popen', side_effect=stop), \
             patch.object(server, 'urlopen', side_effect=stop), patch('os.system', side_effect=stop):
            client = self.learner()
            solve_missions(client)
            for capture in fixtures.CAPTURES:
                for view in ('photo', 'overlay'):
                    client.get(f'/api/onboarding/fixtures/{capture}.svg?view={view}')
            client.post('/api/onboarding/tasks/meet-jarvis.practice/attempt', json={'command': '$(reboot)'})
        self.assertEqual(list(self.runs.iterdir()), [])
        self.assertEqual(list(self.monitor.iterdir()), [])

    def test_training_fixtures_are_labeled_and_inert(self):
        client = self.learner()
        response = client.get('/api/onboarding/fixtures/T-104.svg?view=overlay&highlight=5')
        self.assertEqual(response.headers['content-type'], 'image/svg+xml')
        self.assertIn("default-src 'none'", response.headers['content-security-policy'])
        self.assertIn(fixtures.FIXTURE_NOTICE, response.text)
        self.assertNotRegex(response.text.lower(), r'<script|onload=|href=')
        self.assertEqual(client.get('/api/onboarding/fixtures/T-104.svg?view=raw').status_code, 404)
        self.assertEqual(client.get('/api/onboarding/fixtures/..%2Fserver.svg').status_code, 404)
        detail = client.get('/api/onboarding/captures/T-104').json()
        self.assertTrue(detail['training_fixture'])
        self.assertNotIn('laptop', [d['category'] for d in detail['detections']])
        categories = {d['category'] for capture in fixtures.CAPTURES for d in fixtures.detections(capture)}
        sam3 = (HERE.parents[1] / 'src/jarvis/vision/sam3_process.py').read_text()
        self.assertTrue(all(f'"{c}"' in sam3 for c in categories), categories)

    def test_development_reset_is_off_by_default(self):
        client = self.learner()
        solve_missions(client, 1)
        self.assertEqual(client.post('/api/onboarding/reset').status_code, 404)
        onboarding.configure(store=self.config.store, enrollment_code=CLASS_CODE, dev_reset=True)
        self.assertTrue(self.missions(client)['dev_reset'])
        self.assertEqual(client.post('/api/onboarding/reset').status_code, 200)
        self.assertEqual(self.missions(client)['progress']['completed_tasks'], 0)

    def test_admin_tool_lists_resets_and_deletes_learners(self):
        client = self.learner()
        solve_missions(client, 1)
        path = str(self.config.store.path)
        with patch('sys.stdout') as out:
            self.assertEqual(onboarding_admin.main(['--state', path, 'list']), 0)
            self.assertEqual(onboarding_admin.main(['--state', path, 'reset', 'ada']), 0)
            self.assertEqual(onboarding_admin.main(['--state', path, 'reset', 'nobody']), 1)
        printed = ''.join(str(call.args[0]) for call in out.write.call_args_list)
        self.assertIn('ada', printed)
        self.assertNotIn('correct-horse', printed)
        self.assertEqual(self.missions(client)['progress']['completed_tasks'], 0)  # server sees the change
        with patch('sys.stdout'):
            self.assertEqual(onboarding_admin.main(['--state', path, 'delete', 'ada']), 0)
        self.assertEqual(client.get('/api/onboarding/missions').status_code, 401)


class StylesheetTests(unittest.TestCase):
    FRONTEND = HERE.parent / 'frontend'

    def test_onboarding_rules_are_scoped_to_the_component(self):
        css = (self.FRONTEND / 'onboarding.css').read_text()
        css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
        css = re.sub(r'@[^{;]+\{', '{', css)  # keep the rules inside @media
        selectors = re.findall(r'([^{};]+)\{', css)
        self.assertTrue(selectors)
        for group in selectors:
            for selector in group.split(','):
                selector = selector.strip()
                if not selector or re.fullmatch(r'(from|to|\d+%)', selector):
                    continue
                with self.subTest(selector=selector):
                    self.assertTrue(selector.startswith('.jarvis-onboarding'), selector)

    def test_component_uses_shared_variables_not_scattered_colors(self):
        component = (self.FRONTEND / 'scss' / '_jarvis-onboarding.scss').read_text()
        self.assertNotRegex(component, r'#[0-9a-fA-F]{3,8}\b')
        self.assertNotIn('!important;', component.replace('transition: none !important; scroll-behavior: auto !important;', ''))
        html = (self.FRONTEND / 'onboarding.html').read_text() + (self.FRONTEND / 'login.html').read_text()
        self.assertNotRegex(html, r'\sstyle=|<style')
        self.assertEqual(html.count('onboarding.css'), 2)

    @unittest.skipUnless(shutil.which('sass'), 'Dart Sass is not installed')
    def test_compiled_stylesheet_is_current(self):
        result = subprocess.run(['sass', '--no-source-map', '--silence-deprecation=import', '--style=expanded',
                                 str(self.FRONTEND / 'scss' / 'onboarding.scss')], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), (self.FRONTEND / 'onboarding.css').read_text().strip(),
                         'Recompile Jarvis-Web/frontend/onboarding.css (see docs/ONBOARDING.md).')


if __name__ == '__main__':
    unittest.main()
