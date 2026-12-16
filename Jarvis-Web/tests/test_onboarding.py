"""Training gate, progress, and grading checks with temporary state only.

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
from onboarding_store import Store, new_token, record_id  # noqa: E402
from onboarding_support import SERVICE_TOKEN, temporary_settings  # noqa: E402

PROTECTED = ['/', '/static/index.html', '/static/./index.html', '/static/onboarding.html', '/api/latest',
             '/api/occupancy', '/api/capture-status', '/api/object-monitor', '/api/mask-categories',
             '/api/live/stream.mjpg', '/api/detections/run', '/api/overlay/run', '/runs/run/original.png',
             '/docs', '/openapi.json', '/future-route', '/login']
CANONICAL = {'spotify_play': lambda step: f"play {step['song']['title']}", 'spotify_pause': lambda step: 'stop the music'}


def mission_of(catalog, mission_id):
    return next(m for m in catalog['missions'] if m['id'] == mission_id)


def attempt(client, task_id, **body):
    return client.post(f'/api/onboarding/tasks/{task_id}/attempt', json=body).json()


def act(client, task_id, **body):
    return client.post(f'/api/onboarding/tasks/{task_id}/sandbox', json=body).json()


def solve(client, task_id):
    """Complete one activity through the public API, as a learner would."""
    _, task = TASKS[task_id]
    kind = task['kind']
    if kind == 'pick':
        return attempt(client, task_id, target=task['accept'][0])
    if kind == 'command':
        result = None
        for step in task['steps']:
            result = attempt(client, task_id, command=CANONICAL[step['intent']](step))
        return result
    if kind == 'compare':
        return attempt(client, task_id, answers=task['answers'])
    if kind == 'shell':
        # Linux Lab grading needs a real sandbox; test_linux_lab.py covers it.
        # Here only the journey around it is under test.
        with patch.object(onboarding.linux_lab, 'check', return_value=(True, 'Correct.', [])):
            return attempt(client, task_id, answers={})
    expect, result = task['expect'], None
    if 'filter' in expect:
        result = act(client, task_id, action='filter', enabled=expect['filter'])
    if 'capture' in expect:
        result = act(client, task_id, action='open', capture=expect['capture'])
    if expect.get('view'):
        result = act(client, task_id, action='view', view=expect['view'])
    if 'detection' in expect:
        detection = fixtures.detection_by_label(expect['capture'], expect['detection'])
        result = act(client, task_id, action='select', detection=detection['id'])
    if task.get('fields'):
        return attempt(client, task_id, answers=task['answers'])
    return result


def solve_missions(client, until=None):
    """Complete every mission before the one named until (all of them if None)."""
    for mission in MISSIONS:
        if mission['id'] == until:
            break
        for task in mission['tasks']:
            result = solve(client, task['id'])
            assert result['task_completed'], (task['id'], result)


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

    def browser(self):
        """A browser that has opened the training page and holds its cookie."""
        client = TestClient(server.app)
        response = client.get('/onboarding')
        self.assertEqual(response.status_code, 200, response.text)
        return client

    def missions(self, client):
        return client.get('/api/onboarding/missions').json()

    # ------------------------------------------------------------------ access
    def test_a_new_browser_only_reaches_training_and_static_assets(self):
        client = TestClient(server.app)
        for path in PROTECTED:
            with self.subTest(path=path):
                response = client.get(path, follow_redirects=False)
                if path.startswith(('/api/', '/runs/')):
                    self.assertEqual(response.status_code, 403)
                    self.assertNotIn('runs', response.json())
                else:
                    self.assertEqual((response.status_code, response.headers['location']), (303, '/onboarding'))
        for path in ['/api/onboarding/missions', '/api/onboarding/status']:
            self.assertEqual(client.get(path).status_code, 403)
        for asset in ['/static/style.css', '/static/onboarding.css', '/static/onboarding.js']:
            self.assertEqual(client.get(asset).status_code, 200, asset)
        page = client.get('/onboarding')
        self.assertIn('Learn Jarvis by using it', page.text)
        cookie = page.headers['set-cookie'].lower()
        self.assertIn('jarvis_training=', cookie)
        self.assertIn('httponly', cookie)
        self.assertIn('samesite=lax', cookie)
        # No accounts, passwords, or class codes remain.
        for gone in ['/api/auth/login', '/api/auth/register', '/logout']:
            self.assertIn(client.post(gone, json={}, follow_redirects=False).status_code, {303, 403}, gone)
        self.assertNotRegex(page.text.lower(), r'password|class code|learner id|sign in')

    def test_visiting_the_page_twice_keeps_the_same_record(self):
        client = self.browser()
        first = client.get('/api/onboarding/status').json()['record']
        self.assertNotIn('set-cookie', client.get('/onboarding').headers)
        self.assertEqual(client.get('/api/onboarding/status').json()['record'], first)
        # Visiting alone stores nothing; a record is written once training starts.
        self.assertFalse(self.config.store.path.exists())

    def test_a_browser_in_training_cannot_bypass_it(self):
        client = self.browser()
        solve_missions(client, 'final')
        for path in PROTECTED:
            with self.subTest(path=path):
                response = client.get(path, follow_redirects=False)
                if path.startswith(('/api/', '/runs/')):
                    self.assertEqual(response.status_code, 403)
                else:
                    self.assertEqual((response.status_code, response.headers['location']), (303, '/onboarding'))

    def test_access_levels_normalize_paths(self):
        cases = {'/static/../api/latest': 'unlocked', '//static/index.html': 'unlocked', '/static/x/../index.html': 'unlocked',
                 '/static/INDEX.HTML': 'unlocked', '/static/app.js': 'public', '/api/onboarding/../latest': 'unlocked',
                 '/api/onboardingx': 'unlocked', '/api/onboarding/missions': 'training', '/onboarding': 'training',
                 '/login': 'unlocked', '': 'unlocked'}
        for path, level in cases.items():
            with self.subTest(path=path):
                self.assertEqual(onboarding.access_level(path), level)

    def test_forged_flags_cookies_and_tokens_cannot_unlock(self):
        client = self.browser()
        client.cookies.set('jarvis_onboarding_complete', 'true')
        client.cookies.set('unlocked', '1')
        forged = {'answers': {}, 'completed': True, 'status': 'completed', 'task_completed': True, 'unlocked': True}
        for task_id in ['explore.live', 'explore.saved']:
            result = client.post(f'/api/onboarding/tasks/{task_id}/attempt', json=forged)
            self.assertEqual(result.status_code, 400)  # a pick needs a target; flags are ignored
        self.assertEqual(client.post('/api/onboarding/missions', json={'unlocked': True}).status_code, 405)
        self.assertEqual(client.get('/api/latest', headers={'X-Onboarding-Complete': 'true'}).status_code, 403)
        self.assertEqual(self.missions(client)['progress']['completed_tasks'], 0)
        for token in ['forged', 'a' * 42, 'a' * 43 + '!', '../' * 15]:
            stranger = TestClient(server.app)
            stranger.cookies.set(onboarding.COOKIE, token)
            self.assertEqual(stranger.get('/api/latest').status_code, 403, token)
        # A well-formed made-up token is simply a fresh, empty record.
        stranger = TestClient(server.app)
        stranger.cookies.set(onboarding.COOKIE, new_token())
        self.assertEqual(self.missions(stranger)['progress']['completed_tasks'], 0)

    def test_answer_keys_never_reach_the_browser(self):
        client = self.browser()
        keys = set()

        def walk(value):
            if isinstance(value, dict):
                keys.update(value)
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
        catalog = self.missions(client)
        walk(catalog)
        self.assertFalse(keys & {'answers', 'expect', 'steps', 'feedback', 'accept', 'check'}, keys)
        self.assertNotIn('"intent"', json.dumps(catalog))
        tasks = [t for m in catalog['missions'] for t in m['tasks']]
        self.assertTrue(all(t['hints'] == [] and t['hint_total'] > 0 for t in tasks))
        for task in tasks:
            if task['kind'] == 'compare':
                self.assertIsNone(task['reveal'])
                self.assertNotIn('changes', task['captures']['after'])
        # The images mission does not show change reports either.
        solve_missions(client, 'images')
        self.assertNotIn('changes', act(client, 'images.overlay', action='open', capture='T-101')['capture'])

    # ----------------------------------------------------------------- grading
    def test_dashboard_preview_clicks_get_specific_feedback(self):
        client = self.browser()
        wrong = attempt(client, 'explore.live', target='bar-1030')
        self.assertEqual(wrong['status'], 'try_again')
        self.assertIn('10:30', wrong['message'])
        self.assertIn('live view', wrong['message'])
        self.assertIn('archive', attempt(client, 'explore.live', target='nav-archive')['message'])
        self.assertEqual(client.post('/api/onboarding/tasks/explore.live/attempt', json={'target': 'nav-admin'}).status_code, 400)
        self.assertEqual(attempt(client, 'explore.live', target='live-start')['status'], 'completed')
        self.assertIn('10:20', attempt(client, 'explore.saved', target='bar-1020')['message'])
        self.assertIn('only this moment', attempt(client, 'explore.saved', target='nav-live')['message'])
        self.assertIn('people graph', attempt(client, 'explore.saved', target='capture-T-203')['message'])
        self.assertIn('10:50 AM', attempt(client, 'explore.saved', target='capture-T-205')['message'])
        # An unanalyzed photo has no people count, so there is no bar to click.
        self.assertEqual(client.post('/api/onboarding/tasks/explore.saved/attempt', json={'target': 'bar-1010'}).status_code, 400)
        done = attempt(client, 'explore.saved', target='bar-1030')
        self.assertTrue(done['mission_completed'])

    def test_dashboard_preview_matches_the_real_graph_and_archive(self):
        """Like /api/occupancy and app.js: analyzed photos only, each bar opens its photo."""
        preview = self.missions(self.browser())['missions'][0]['tasks'][1]['preview']
        bars = {bar['time']: bar for bar in preview['bars']}
        self.assertEqual(bars['10:10']['people'], None)
        self.assertNotIn('id', bars['10:10'])
        self.assertEqual((bars['10:30']['id'], bars['10:30']['people'], bars['10:30']['capture']), ('bar-1030', 3, 'T-203'))
        for bar in preview['bars']:
            self.assertEqual(bar['people'], fixtures.people(bar['capture']))
        # Daily captures: newest first, like /api/latest.
        self.assertEqual([c['id'] for c in preview['captures']], ['T-206', 'T-205', 'T-204', 'T-203', 'T-202', 'T-201'])
        # The real schedule (systemd/user/jarvis-capture.timer): every ten minutes.
        minutes = [int(b['time'].split(':')[0]) * 60 + int(b['time'].split(':')[1]) for b in preview['bars']]
        self.assertTrue(all(b - a == 10 for a, b in zip(minutes, minutes[1:])))

    def test_hints_and_wrong_answers_never_complete_an_activity(self):
        client = self.browser()
        for _ in range(5):
            hints = client.post('/api/onboarding/tasks/explore.live/hint').json()
        self.assertEqual(len(hints['hints']), len(TASKS['explore.live'][1]['hints']))
        self.assertFalse(hints['more'])
        for target in ['nav-overview', 'nav-health', 'capture-T-201', 'bar-1040']:
            self.assertFalse(attempt(client, 'explore.live', target=target)['task_completed'])
        mission = self.missions(client)['missions'][0]
        self.assertFalse(mission['tasks'][0]['completed'])
        self.assertEqual(len(mission['tasks'][0]['hints']), 2)  # revealed hints persist

    def test_later_missions_stay_locked_until_earlier_ones_pass(self):
        client = self.browser()
        self.assertEqual(client.post('/api/onboarding/tasks/music.play/attempt', json={'command': 'play Neon Harbor'}).status_code, 409)
        self.assertEqual(client.post('/api/onboarding/tasks/final.music/hint').status_code, 409)
        self.assertEqual(client.post('/api/onboarding/tasks/images.select/sandbox', json={'action': 'clear'}).status_code, 409)
        self.assertEqual(client.post('/api/onboarding/tasks/unknown/attempt', json={}).status_code, 404)
        solve_missions(client, 'linux-basics')
        statuses = [(m['id'], m['status']) for m in self.missions(client)['missions']]
        self.assertEqual(statuses, [('explore', 'completed'), ('linux-basics', 'current'), ('music', 'locked'),
                                    ('images', 'locked'), ('changes', 'locked'), ('evidence', 'locked'),
                                    ('linux-practice', 'locked'), ('final', 'locked')])
        # The introductory Linux Lab is required before the rest of the journey.
        self.assertEqual(client.post('/api/onboarding/tasks/linux-practice.pipeline/attempt',
                                     json={'answers': {'fails': 'skipped'}}).status_code, 409)

    def test_music_commands_drive_the_simulated_player(self):
        client = self.browser()
        solve_missions(client, 'music')
        player = lambda: mission_of(self.missions(client), 'music')['tasks'][1]['player']
        self.assertEqual(player()['state'], 'stopped')
        solve(client, 'music.play')
        early = attempt(client, 'music.stop', command='stop the music')
        self.assertIn('request a song', early['message'])
        self.assertEqual(early['player']['state'], 'stopped')
        wrong = attempt(client, 'music.stop', command='play Neon Harbor')
        self.assertIn('“neon harbor”', wrong['message'])
        self.assertEqual(wrong['player']['state'], 'stopped')
        first = attempt(client, 'music.stop', command='Hey Jarvis, play the song Orbit Lines by Glass Signal!')
        self.assertEqual((first['status'], first['step'], first['player']['state']), ('in_progress', 1, 'playing'))
        self.assertTrue(first['simulated'])
        self.assertEqual(first['reply'], 'Playing Orbit Lines by Glass Signal.')
        self.assertEqual(player()['song']['title'], 'Orbit Lines')
        self.assertIn('cancel', attempt(client, 'music.stop', command='Jarvis stop')['message'])
        self.assertEqual(player()['state'], 'playing')
        done = attempt(client, 'music.stop', command='PAUSE THE MUSIC')
        self.assertEqual((done['status'], done['player']['state']), ('completed', 'stopped'))
        self.assertTrue(done['mission_completed'])

    def test_image_selection_works_the_same_by_click_and_by_list(self):
        client = self.browser()
        solve_missions(client, 'images')
        # Like the dashboard, the day opens on the latest capture, in Photo view.
        start = client.get('/api/onboarding/tasks/images.overlay/sandbox').json()
        self.assertEqual(([c['id'] for c in start['captures']], start['capture']['id'], start['view']),
                         (['T-102', 'T-101', 'T-100'], 'T-102', 'original'))
        self.assertIn('isn’t the one', attempt(client, 'images.overlay')['message'])
        self.assertEqual(act(client, 'images.overlay', action='open', capture='T-100')['status'], 'working')
        self.assertEqual(act(client, 'images.overlay', action='view', view='overlay')['status'], 'working')
        self.assertIn('isn’t the one', attempt(client, 'images.overlay')['message'])
        done = act(client, 'images.overlay', action='open', capture='T-101')
        self.assertEqual((done['status'], done['task_completed']), ('completed', True))
        # The sandbox is shared within the mission, so the overlay is still on.
        state = act(client, 'images.select', action='open', capture='T-102')
        self.assertEqual((state['view'], state['detection']), ('overlay', None))
        right_phone = fixtures.SPOT['right_phone']
        by_click = act(client, 'images.select', action='hit', x=right_phone[0] + 4, y=right_phone[1] + 4)
        phone_1 = fixtures.detection_by_label('T-102', 'phone 1')
        by_list = act(client, 'images.select', action='select', detection=phone_1['id'])
        self.assertEqual(by_click['detection'], by_list['detection'])
        self.assertEqual(by_click['message'], by_list['message'])
        self.assertIn('right desk', by_click['message'])
        self.assertEqual(by_click['status'], 'try_again')
        missed = act(client, 'images.select', action='hit', x=600, y=20)
        self.assertEqual((missed['message'], missed['detection']),
                         ('No selected-category mask at this point. Try another object or choose from the list.', None))
        # app.js setView() clears the selected object.
        act(client, 'images.select', action='select', detection=phone_1['id'])
        self.assertIsNone(act(client, 'images.select', action='view', view='original')['detection'])
        act(client, 'images.select', action='view', view='overlay')
        self.assertEqual(client.post('/api/onboarding/tasks/images.select/sandbox', json={'action': 'open', 'capture': 'T-999'}).status_code, 400)
        self.assertEqual(client.post('/api/onboarding/tasks/images.select/sandbox', json={'action': 'select', 'detection': 63}).status_code, 400)
        left_phone = fixtures.SPOT['left_phone']
        clicked = act(client, 'images.select', action='hit', x=left_phone[0] + 6, y=left_phone[1] + 4)
        self.assertEqual((clicked['status'], clicked['detection']['number']), ('completed', 2))

    def test_comparisons_teach_that_not_detected_is_not_removed(self):
        client = self.browser()
        solve_missions(client, 'changes')
        wrong = attempt(client, 'changes.new', answers={'event': 'none'})
        self.assertEqual((wrong['status'], wrong['fields'][0]['status']), ('try_again', 'try_again'))
        self.assertIsNone(wrong['reveal'])
        right = attempt(client, 'changes.new', answers={'event': 'new_object'})
        self.assertEqual(right['reveal'], [{'event': 'new_object', 'message': 'NEW OBJECT DETECTED: phone_1'}])
        gone = attempt(client, 'changes.hidden', answers={'conclusion': 'gone'})
        self.assertIn('isn’t proof', gone['fields'][0]['message'])
        self.assertEqual(attempt(client, 'changes.hidden', answers={'conclusion': 'blocked'})['status'], 'completed')
        self.assertIn('already tracks', attempt(client, 'changes.returned', answers={'event': 'new_object'})['fields'][0]['message'])
        back = attempt(client, 'changes.returned', answers={'event': 'object_returned'})
        self.assertIn('laptop_1 RETURNED TO DESIGNATED LOCATION', [c['message'] for c in back['reveal']])
        self.assertTrue(back['mission_completed'])
        self.assertTrue(all(t['reveal'] for t in mission_of(self.missions(client), 'changes')['tasks']))

    def test_filter_hides_without_deleting_and_tells_unknown_from_unchanged(self):
        client = self.browser()
        solve_missions(client, 'evidence')
        state = act(client, 'evidence.filter', action='filter', enabled=True)
        self.assertEqual((state['shown'], state['total'], state['status']), (3, 6, 'completed'))
        self.assertEqual([c['id'] for c in state['captures']], ['T-206', 'T-205', 'T-203'])
        # The selection moves to the first capture still shown, as in app.js.
        self.assertEqual(state['capture']['id'], 'T-206')
        self.assertEqual(client.post('/api/onboarding/tasks/evidence.returned/sandbox', json={'action': 'open', 'capture': 'T-202'}).status_code, 400)
        opened = act(client, 'evidence.returned', action='open', capture='T-205')
        self.assertIn('object_returned', [c['event'] for c in opened['capture']['changes']])
        self.assertIn('new object', attempt(client, 'evidence.returned', answers={'object': 'phone_1'})['fields'][0]['message'])
        self.assertEqual(attempt(client, 'evidence.returned', answers={'object': 'chair_2'})['status'], 'completed')
        self.assertIn('filter off', attempt(client, 'evidence.unknown', answers={'known': 'unknown'})['message'])
        state = act(client, 'evidence.unknown', action='filter', enabled=False)
        self.assertEqual(state['shown'], 6)
        summaries = {c['id']: (c['summary'], c['analyzed']) for c in state['captures']}
        self.assertEqual(summaries['T-201'], ('Not analyzed', False))
        self.assertEqual(summaries['T-202'], ('No confirmed changes', True))
        self.assertIsNone(act(client, 'evidence.unknown', action='open', capture='T-201')['capture']['changes'])
        self.assertIn('No confirmed changes', attempt(client, 'evidence.unknown', answers={'known': 'nothing'})['fields'][0]['message'])
        self.assertIn('never delete', attempt(client, 'evidence.unknown', answers={'known': 'deleted'})['fields'][0]['message'])
        self.assertEqual(attempt(client, 'evidence.unknown', answers={'known': 'unknown'})['status'], 'completed')

    # ------------------------------------------------------- unlock and records
    def test_the_final_challenge_unlocks_the_dashboard(self):
        client = self.browser()
        solve_missions(client, 'final')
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
        self.assertIn('href="/onboarding"', home.text)
        self.assertNotIn('/logout', home.text)
        self.assertEqual(client.get('/static/index.html').status_code, 200)
        latest = client.get('/api/latest?day=2026-12-07')
        self.assertEqual((latest.status_code, latest.json()['runs']), (200, []))
        self.assertEqual(client.get('/api/object-monitor').json()['recent_events'], [])
        self.assertEqual(client.get('/api/mask-categories').status_code, 200)
        # Missions stay open for review, and replaying them does not relock.
        self.assertEqual(client.get('/onboarding').status_code, 200)
        self.assertEqual(attempt(client, 'explore.live', target='bar-1030')['status'], 'try_again')
        self.assertTrue(client.get('/api/onboarding/status').json()['unlocked'])
        self.assertEqual(client.get('/api/latest').status_code, 200)

    def test_one_browsers_progress_never_unlocks_another(self):
        ada, grace = self.browser(), self.browser()
        solve_missions(ada)
        self.assertEqual(ada.get('/', follow_redirects=False).status_code, 200)
        self.assertEqual(grace.get('/', follow_redirects=False).headers['location'], '/onboarding')
        self.assertEqual(grace.get('/api/latest').status_code, 403)
        self.assertEqual(self.missions(grace)['progress']['completed_tasks'], 0)
        self.assertNotEqual(self.missions(ada)['record'], self.missions(grace)['record'])

    def test_progress_survives_reload_and_server_restart(self):
        client = self.browser()
        solve_missions(client, 'images')
        act(client, 'images.overlay', action='open', capture='T-100')
        before = self.missions(client)
        self.assertEqual(self.missions(client), before)  # reload
        stored = self.config.store.path.read_text()
        self.assertNotIn(client.cookies.get(onboarding.COOKIE), stored)  # only the digest is stored
        onboarding.configure(store=Store(self.config.store.path))  # a new server process
        again = self.missions(client)
        self.assertEqual(again['progress'], before['progress'])
        self.assertEqual([m['status'] for m in again['missions']][:4], ['completed', 'completed', 'completed', 'current'])
        self.assertEqual(act(client, 'images.overlay', action='view', view='original')['capture']['id'], 'T-100')

    def test_idle_records_are_pruned(self):
        old = new_token()
        self.config.store.update_progress(record_id(old), lambda p: p['completed'].update({'explore.live': 'x'}))
        with patch('onboarding_store.now', return_value=__import__('datetime').datetime(2099, 1, 1, tzinfo=__import__('datetime').timezone.utc)):
            self.config.store.update_progress(record_id(new_token()), lambda p: None)
        self.assertEqual(len(self.config.store.records()), 1)
        self.assertEqual(self.config.store.progress(record_id(old))['completed'], {})

    def test_cross_site_writes_are_refused_even_behind_a_proxy(self):
        client = self.browser()
        url = '/api/onboarding/tasks/explore.live/attempt'
        self.assertEqual(client.post(url, json={'target': 'nav-live'}, headers={'Origin': 'https://attacker.example'}).status_code, 403)
        self.assertEqual(client.post(url, json={'target': 'nav-live'}, headers={'Sec-Fetch-Site': 'cross-site'}).status_code, 403)
        self.assertEqual(client.post(url, json={'target': 'nav-live'}, headers={'Sec-Fetch-Site': 'same-site'}).status_code, 403)
        # NetBird may forward a different Host; browsers still say same-origin.
        proxied = {'Origin': 'https://jarvis.proxy.example', 'Sec-Fetch-Site': 'same-origin'}
        self.assertEqual(client.post(url, json={'target': 'nav-overview'}, headers=proxied).status_code, 200)
        forwarded = {'Origin': 'https://jarvis.proxy.example', 'X-Forwarded-Host': 'jarvis.proxy.example'}
        self.assertEqual(client.post(url, json={'target': 'nav-overview'}, headers=forwarded).status_code, 200)

    # --------------------------------------------------- service integrations
    def test_service_token_reads_only_room_answer_endpoints(self):
        onboarding.configure(store=self.config.store, service_token=SERVICE_TOKEN)
        client = TestClient(server.app)
        headers = {'X-Jarvis-Service-Token': SERVICE_TOKEN}
        with patch.object(server, 'capture_runtime', return_value={}):
            self.assertEqual(client.get('/api/occupancy', headers=headers).status_code, 200)
            self.assertEqual(client.get('/api/capture-status', headers=headers).status_code, 200)
            self.assertEqual(client.get('/api/capture-status', headers={'X-Jarvis-Service-Token': 'x' * 40}).status_code, 403)
        for path in ['/api/latest', '/api/object-monitor', '/runs/run/original.png', '/', '/api/onboarding/missions']:
            self.assertIn(client.get(path, headers=headers, follow_redirects=False).status_code, {403, 303}, path)
        onboarding.configure(store=self.config.store, service_token='too-short')
        self.assertEqual(client.get('/api/occupancy', headers={'X-Jarvis-Service-Token': 'too-short'}).status_code, 403)

    # -------------------------------------------------------- training sandbox
    def test_training_has_no_hardware_shell_or_archive_side_effects(self):
        stop = AssertionError('Training must not run commands or contact devices')
        with patch.object(subprocess, 'run', side_effect=stop), patch.object(subprocess, 'Popen', side_effect=stop), \
             patch.object(server, 'urlopen', side_effect=stop), patch('os.system', side_effect=stop):
            client = self.browser()
            solve_missions(client)
            for capture in fixtures.CAPTURES:
                for view in ('original', 'overlay'):
                    client.get(f'/api/onboarding/fixtures/{capture}.svg?view={view}')
            attempt(client, 'music.play', command='$(reboot)')
            attempt(client, 'music.play', command="play x; __import__('os').system('id')")
        self.assertEqual(list(self.runs.iterdir()), [])
        self.assertEqual(list(self.monitor.iterdir()), [])

    def test_sample_captures_are_labeled_and_inert(self):
        client = self.browser()
        response = client.get('/api/onboarding/fixtures/T-104.svg?view=overlay&highlight=5')
        self.assertEqual(response.headers['content-type'], 'image/svg+xml')
        self.assertIn("default-src 'none'", response.headers['content-security-policy'])
        self.assertIn(fixtures.FIXTURE_NOTICE, response.text)
        self.assertNotRegex(response.text.lower(), r'<script|onload=|href=')
        self.assertEqual(client.get('/api/onboarding/fixtures/T-104.svg?view=raw').status_code, 404)
        self.assertEqual(client.get('/api/onboarding/fixtures/..%2Fserver.svg').status_code, 404)
        self.assertNotIn('laptop', [d['category'] for d in fixtures.detections('T-104')])
        categories = {d['category'] for capture in fixtures.CAPTURES for d in fixtures.detections(capture)}
        sam3 = (HERE.parents[1] / 'src/jarvis/vision/sam3_process.py').read_text()
        self.assertTrue(all(f'"{c}"' in sam3 for c in categories), categories)

    def test_development_reset_is_off_by_default(self):
        client = self.browser()
        solve_missions(client, 'linux-basics')
        self.assertEqual(client.post('/api/onboarding/reset').status_code, 404)
        onboarding.configure(store=self.config.store, dev_reset=True)
        self.assertTrue(self.missions(client)['dev_reset'])
        self.assertEqual(client.post('/api/onboarding/reset').status_code, 200)
        self.assertEqual(self.missions(client)['progress']['completed_tasks'], 0)

    def test_admin_tool_lists_resets_and_deletes_records(self):
        client = self.browser()
        solve_missions(client, 'linux-basics')
        short = self.missions(client)['record']
        path = str(self.config.store.path)
        with patch('sys.stdout') as out:
            self.assertEqual(onboarding_admin.main(['--state', path, 'list']), 0)
            self.assertEqual(onboarding_admin.main(['--state', path, 'reset', short]), 0)
            self.assertEqual(onboarding_admin.main(['--state', path, 'reset', 'abc']), 1)
        printed = ''.join(str(call.args[0]) for call in out.write.call_args_list)
        self.assertIn(short, printed)
        self.assertNotIn(client.cookies.get(onboarding.COOKIE), printed)
        self.assertEqual(self.missions(client)['progress']['completed_tasks'], 0)  # the server sees the change
        with patch('sys.stdout'):
            self.assertEqual(onboarding_admin.main(['--state', path, 'delete', short]), 0)
        self.assertEqual(self.config.store.records(), [])


class StylesheetTests(unittest.TestCase):
    FRONTEND = HERE.parent / 'frontend'
    COMPONENT = FRONTEND / 'scss' / 'jarvis-onboarding.scss'

    def test_compiled_rules_are_nested_beneath_the_component(self):
        css = (self.FRONTEND / 'onboarding.css').read_text()
        css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
        css = re.sub(r'@[^{;]+\{', '{', css)  # keep the rules inside @media
        selectors = re.findall(r'([^{};]+)\{', css)
        self.assertTrue(selectors)
        for group in selectors:
            for selector in group.split(','):
                selector = selector.strip()
                if not selector:
                    continue
                with self.subTest(selector=selector):
                    self.assertTrue(selector == '.jarvis-onboarding' or selector.startswith('.jarvis-onboarding '), selector)

    def test_component_follows_the_ocs_sass_guide(self):
        component = self.COMPONENT.read_text()
        self.assertTrue(component.startswith('@import "materials/main.scss";'))
        self.assertNotRegex(component, r'#[0-9a-fA-F]{3,8}\b')  # colors only from shared variables
        for variable in ['$accent', '$text', '$text-muted', '$bg-1', '$bg-2', '$green', '$red', '$spacing-', '$radius-']:
            self.assertIn(variable, component)
        # Ruby Sass in the OCS Jekyll build: no module system or modern color syntax.
        self.assertNotRegex(component, r'@use|@forward|math\.|color\.|rgba?\([^)]*/')
        self.assertNotIn('!important;', component.replace('transition: none !important; scroll-behavior: auto !important;', ''))
        html = (self.FRONTEND / 'onboarding.html').read_text()
        self.assertNotRegex(html, r'\sstyle=|<style')
        self.assertEqual(html.count('onboarding.css'), 1)
        script = (self.FRONTEND / 'onboarding.js').read_text()
        self.assertNotRegex(script, r'\.style\.|innerHTML|insertAdjacentHTML|eval\(|new Function')

    @unittest.skipUnless(shutil.which('sass'), 'Dart Sass is not installed')
    def test_compiled_stylesheet_is_current(self):
        result = subprocess.run(['sass', '--no-source-map', '--silence-deprecation=import,global-builtin', '--style=expanded',
                                 str(self.FRONTEND / 'scss' / 'onboarding.scss')], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), (self.FRONTEND / 'onboarding.css').read_text().strip(),
                         'Recompile Jarvis-Web/frontend/onboarding.css (see docs/ONBOARDING.md).')


class RealJarvisTests(unittest.TestCase):
    """Training must teach the real website, schedule, and monitor, not invented ones."""
    ROOT = HERE.parent.parent
    FRONTEND = HERE.parent / 'frontend'
    # Each training day in order. Captures that were never analyzed are skipped
    # by the monitor; 'hidden-9:10' is the unshown 9:10 picture the 9:20 alert
    # depends on (the same scene as 9:20). The first picture seeds the inventory.
    DAYS = [['T-100', 'T-101', 'T-102', 'hidden-9:10', 'T-104', 'T-106'],
            ['T-201', 'T-202', 'T-203', 'T-204', 'T-205', 'T-206'],
            ['T-301', 'T-302', 'T-303', 'T-304', 'T-305']]

    def replay(self, day):
        """object_monitor.py's rules: ROI match, two misses before MISSING, RETURNED
        only after MISSING, unmatched detections become new numbered objects."""
        margin, tracked, people, expected = 100, {}, None, {}
        for step, capture_id in enumerate(day):
            capture = fixtures.CAPTURES[capture_id if capture_id in fixtures.CAPTURES else 'T-104']
            if capture['changes'] is None and step:
                continue  # never analyzed, so the monitor never saw it
            found = [o for o in capture['objects'] if o['detected']]
            count = sum(o['category'] == 'person' for o in found)
            things = [o for o in found if o['category'] != 'person']
            events = []
            if people is not None and count != people:
                events.append(f'PERSON COUNT CHANGED: {people} -> {count}')
            people, used = count, set()
            for name, item in tracked.items():
                x1, y1, x2, y2 = item['roi']
                match = next((i for i, o in enumerate(things) if i not in used and o['category'] == item['type']
                              and x1 <= (o['box'][0] + o['box'][2]) / 2 <= x2 and y1 <= (o['box'][1] + o['box'][3]) / 2 <= y2), None)
                if match is not None:
                    used.add(match)
                    if item['status'] == 'missing':
                        events.append(f'{name} RETURNED TO DESIGNATED LOCATION')
                    item.update(status='present', misses=0, alerted=False)
                else:
                    item['misses'] += 1
                    if item['misses'] >= 2:
                        item['status'] = 'missing'
                        if not item['alerted']:
                            item['alerted'] = True
                            events.append(f'{name.upper()} MISSING FROM DESIGNATED LOCATION')
            for i, o in enumerate(things):
                if i in used:
                    continue
                numbers = [int(n.rsplit('_', 1)[1]) for n, t in tracked.items() if t['type'] == o['category']]
                name = f"{o['category']}_{max(numbers, default=0) + 1}"
                x1, y1, x2, y2 = o['box']
                tracked[name] = {'type': o['category'], 'status': 'present', 'misses': 0, 'alerted': False,
                                 'roi': [max(0, x1 - margin), max(0, y1 - margin),
                                         min(fixtures.WIDTH, x2 + margin), min(fixtures.HEIGHT, y2 + margin)]}
                events.append(f'NEW OBJECT DETECTED: {name}')
            if step and capture_id in fixtures.CAPTURES:  # the first picture only seeds the inventory
                expected[capture_id] = events
        return expected

    def test_sample_events_follow_the_object_monitor(self):
        monitor = (self.ROOT / 'src' / 'jarvis' / 'vision' / 'object_monitor.py').read_text()
        self.assertIn('MISSING_FRAMES_REQUIRED = 2', monitor)
        self.assertIn('ROI_MARGIN = 100', monitor)
        for day in self.DAYS:
            for capture_id, events in self.replay(day).items():
                recorded = [c['message'] for c in fixtures.CAPTURES[capture_id]['changes']]
                self.assertEqual(sorted(recorded), sorted(events), capture_id)
                self.assertEqual(fixtures.people(capture_id),
                                 sum(o['category'] == 'person' and o['detected'] for o in fixtures.CAPTURES[capture_id]['objects']))

    def test_sample_times_follow_the_capture_timer(self):
        unit = (self.ROOT / 'systemd' / 'user' / 'jarvis-capture.timer').read_text()
        expressions = [line.split('=', 1)[1] for line in unit.splitlines() if line.startswith('OnCalendar=')]
        from datetime import date
        slots, _ = server.capture_slots(date(2026, 12, 7), expressions)  # a Monday
        clock = {slot.strftime('%I:%M %p').lstrip('0') for slot in slots}
        self.assertEqual(len(slots), 46)
        self.assertEqual((min(slots).strftime('%H:%M'), max(slots).strftime('%H:%M')), ('08:10', '15:40'))
        self.assertTrue(all(b - a == slots[1] - slots[0] for a, b in zip(slots, slots[1:])))
        for capture_id, capture in fixtures.CAPTURES.items():
            self.assertIn(capture['time'], clock, capture_id)

    def test_training_uses_the_dashboard_labels(self):
        dashboard = (self.FRONTEND / 'index.html').read_text() + (self.FRONTEND / 'app.js').read_text()
        training = (self.FRONTEND / 'onboarding.js').read_text()
        missions = json.dumps([m for m in MISSIONS], ensure_ascii=False)
        for label in ['Overview', 'Capture health', 'Live', 'Archive', 'Start live view', 'People in the room',
                      'Capture archive', 'Daily captures', 'Captures with changes only', 'Photo', 'Detection overlay',
                      'Object inspector', 'Clear selection ×', 'Changes in this capture', 'ORIGINAL FRAME',
                      'DETECTION OVERLAY', 'INSPECTING', 'captures on this day shown',
                      'This capture has no recorded change analysis.', 'No confirmed changes recorded for this capture.',
                      'Selected mask highlighted; the rest of the picture is dimmed.',
                      'detections in the selected categories. Choose an object below or click the picture.',
                      'Numbers apply to this picture only. A detection score is a model estimate.',
                      'observed at', 'saved capture']:
            self.assertIn(label, dashboard, label)
            self.assertIn(label, training, label)
        backend = (HERE.parent / 'backend' / 'onboarding.py').read_text()
        miss = 'No selected-category mask at this point. Try another object or choose from the list.'
        self.assertIn(miss, dashboard)
        self.assertIn(miss, backend)
        for summary in ['Not analyzed', 'No confirmed changes', 'recorded', 'inspect frame']:
            self.assertIn(summary, dashboard)
        self.assertEqual(fixtures.summary([{'event': 'new_object', 'message': ''}]), '1 recorded change · inspect frame')
        # The training no longer calls the photo view "Original".
        self.assertNotIn("'Original'", training)
        self.assertNotIn('Original /', missions)

    def test_selected_object_is_drawn_like_the_dashboard_highlight(self):
        """server.py highlight_detection(): dimmed photo, only the selected object outlined."""
        self.assertIn('Image.new(\'RGB\', size, (0, 0, 0)), .63)', (HERE.parent / 'backend' / 'server.py').read_text())
        phone = fixtures.detection_by_label('T-102', 'phone 2')
        for view in ('original', 'overlay'):
            svg = fixtures.render_svg('T-102', view, phone['id'])
            self.assertIn('fill-opacity="0.63"', svg)
            self.assertIn('>phone 2<', svg)
            self.assertNotIn('>monitor 1<', svg)
        self.assertIn('>monitor 1<', fixtures.render_svg('T-102', 'overlay'))
        self.assertNotIn('fill-opacity="0.63"', fixtures.render_svg('T-102', 'overlay'))

    def test_voice_hint_matches_the_real_image_commands(self):
        router = (self.ROOT / 'src' / 'jarvis' / 'assistant' / 'jarvis_assistant.py').read_text()
        self.assertIn('open_latest_image(masked=True)', router)
        self.assertIn('open_latest_image()', router)
        self.assertNotRegex(router, r'open_image\(|open_capture\(')
        hint = ' '.join(TASKS['images.overlay'][1]['hints'])
        self.assertIn('latest image or the latest masked image', hint)


if __name__ == '__main__':
    unittest.main()
