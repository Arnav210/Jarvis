"""Mission board: offline checks with synthetic `gh` output; GitHub is never contacted."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from jarvis.assistant import mission_board as mb
from jarvis.assistant import jarvis_assistant as assistant

NOW = datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)


def project_item(title, status='Todo', priority=None, number=1, kind='Issue', updated='2026-12-06T10:00:00Z', **extra):
    item = {'id': f'PVTI_{number}', 'title': title, 'status': status, 'labels': [], 'assignees': [],
            'content': {'type': kind, 'title': title, 'number': number, 'repository': 'Arnav210/Jarvis',
                        'url': f'https://github.com/Arnav210/Jarvis/issues/{number}', 'updatedAt': updated}}
    if kind == 'DraftIssue':
        item['content'] = {'type': kind, 'title': title, 'body': ''}
    if priority is not None:
        item['priority'] = priority
    item.update(extra)
    return item


def completed(payload, code=0, stderr=''):
    return subprocess.CompletedProcess([], code, stdout=json.dumps(payload), stderr=stderr)


class FakeGh:
    def __init__(self, project=None, issues=None, project_error=None):
        self.project, self.issues, self.project_error = project, issues, project_error
        self.calls = []

    def __call__(self, command, **kwargs):
        self.calls.append(command)
        self.kwargs = kwargs
        if command[1] == 'project':
            if self.project_error:
                return subprocess.CompletedProcess(command, 1, stdout='', stderr=self.project_error)
            return completed({'items': self.project, 'totalCount': len(self.project)})
        return completed(self.issues or [])


class MissionBoardTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(mb.os.environ, {'JARVIS_GH': '/usr/bin/gh'})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_voice_phrases(self):
        yes = ['what is on the board today jarvis', "what's on the board", 'hey jarvis what s on the board today',
               'jarvis what is on the mission board', 'show me the board', 'pull up the project board please',
               'what are my priorities today', 'what are the top priorities', 'read me the board',
               'what are the active objectives']
        no = ['what is on the menu today', 'mission briefing', 'board the plane', 'play board games',
              'what is the board game', 'delete the board', 'move this to done on the board']
        for phrase in yes:
            self.assertTrue(mb.is_board_request(phrase), phrase)
        for phrase in no:
            self.assertFalse(mb.is_board_request(phrase), phrase)
        self.assertTrue(mb.is_personal_board_request('jarvis what is on the mission board today'))
        self.assertTrue(mb.is_personal_board_request('what are my tasks today'))
        self.assertTrue(mb.is_team_board_request("jarvis what's on the team's mission board today"))
        self.assertTrue(mb.is_team_board_request('what is on the teams mission board today'))

    def test_personal_board_filters_to_open_issues_assigned_to_current_user(self):
        items = [
            mb.objective('My issue', assignees=['SoniDhenuva']),
            mb.objective('Someone else issue', assignees=['other-user']),
            mb.objective('My pull request', kind='Pull request', assignees=['SoniDhenuva']),
        ]
        assigned = mb.personal_objectives({'objectives': items}, 'sonidhenuva')
        self.assertEqual([item['title'] for item in assigned], ['My issue'])
        self.assertEqual(mb.spoken_personal(assigned, 'Soni'), 'Hi Soni, your tasks today are: My issue.')
        self.assertIn('no open GitHub issues', mb.spoken_personal([], 'Soni'))

    def test_personal_identity_uses_configured_assignee_not_gh_user(self):
        with patch.dict(mb.os.environ, {'JARVIS_BOARD_ASSIGNEE': '@Sonidhenuva', 'JARVIS_BOARD_NAME': 'Soni'}):
            self.assertEqual(mb.personal_identity(), {'login': 'Sonidhenuva', 'name': 'Soni'})

    def test_project_items_ranked_by_priority_status_and_recency(self):
        gh = FakeGh(project=[
            project_item('Write docs', 'Backlog', 'P2', 1),
            project_item('Ship gestures', 'In Progress', 'P1', 2),
            project_item('Old cleanup', 'Done', 'P0', 3),
            project_item('Fix camera crash', 'Todo', 'P0', 4),
            project_item('Draft idea', 'Todo', None, 5, kind='DraftIssue'),
            project_item('Wire Spotify', 'Blocked', 'P1', 6),
            project_item('Recent P1 todo', 'Todo', 'P1', 7, updated='2026-12-07T09:00:00Z'),
            project_item('Older P1 todo', 'Todo', 'P1', 8, updated='2026-11-01T09:00:00Z'),
        ])
        data = mb.fetch(runner=gh, now=NOW)
        titles = [item['title'] for item in data['objectives']]
        self.assertEqual(titles, ['Fix camera crash', 'Ship gestures', 'Wire Spotify', 'Recent P1 todo',
                                  'Older P1 todo', 'Write docs', 'Draft idea'])
        self.assertEqual(data['source'], 'project')
        self.assertEqual(data['counts'], {'active': 1, 'blocked': 1, 'ready': 4, 'backlog': 1})
        self.assertEqual([item['title'] for item in data['completed']], ['Old cleanup'])
        draft = data['objectives'][-1]
        self.assertEqual((draft['kind'], draft['number'], draft['url'], draft['priority']), ('Draft', None, '', ''))
        command = gh.calls[0]
        self.assertEqual(command[1:5], ['project', 'item-list', '3', '--owner'])
        self.assertEqual(gh.kwargs['timeout'], mb.GH_TIMEOUT)

    def test_page_separates_review_and_done_and_keeps_blocked_work_visible(self):
        gh = FakeGh(project=[
            project_item('Backlog item', 'Backlog', number=1),
            project_item('Ready item', 'Ready', number=2),
            project_item('Active item', 'In Progress', number=3),
            project_item('Blocked item', 'Blocked', number=4),
            project_item('Review item', 'In Review', number=5),
            project_item('Completed earlier', 'Done', 'P0', number=6),
            project_item('Completed later', 'Done', number=7, updated='2026-12-07T09:00:00Z'),
        ])
        payload = mb.page_payload(mb.fetch(runner=gh, now=NOW), NOW)
        self.assertEqual({item['number']: item['column'] for item in payload['objectives']},
                         {1: 'backlog', 2: 'ready', 3: 'active', 4: 'active', 5: 'review'})
        self.assertEqual([item['number'] for item in payload['completed']], [7, 6])
        self.assertEqual(payload['total'], 5)
        self.assertNotIn('Completed earlier', mb.spoken(payload, NOW))

    def test_cache_without_completed_items_is_refreshed_before_its_ttl(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'board.json'
            existing = mb.fetch(runner=FakeGh(project=[]), now=NOW)
            del existing['completed']
            mb.save_cache(existing, path)
            gh = FakeGh(project=[project_item('Finished work', 'Done')])
            upgraded = mb.board(runner=gh, now=NOW, path=path, max_age=60)
            self.assertEqual(len(gh.calls), 1)
            self.assertEqual(upgraded['completed'][0]['title'], 'Finished work')

    def test_priority_words_labels_and_odd_field_names(self):
        self.assertEqual(mb.priority_rank('🔴 Urgent'), 0)
        self.assertEqual(mb.priority_rank('High'), 1)
        self.assertEqual(mb.priority_rank('', ['priority: low']), 3)
        self.assertEqual(mb.priority_rank('', ['p1']), 1)
        self.assertEqual(mb.priority_rank('', ['bug', 'help wanted']), mb.NO_PRIORITY)
        self.assertEqual(mb.field({'Priority Level': 'P2'}, 'priority level'), 'P2')
        for status, bucket in [('In Progress', 'active'), ('🏗 In progress', 'active'), ('Todo', 'ready'),
                               ('Blocked', 'blocked'), ('Done', 'done'), ('', 'backlog'), ('Icebox', 'backlog')]:
            self.assertEqual(mb.status_bucket(status), bucket, status)

    def test_falls_back_to_repository_issues_when_project_unreadable(self):
        gh = FakeGh(project_error='error: your authentication token is missing required scopes [read:project]',
                    issues=[{'number': 1, 'title': 'Flask Integration Plan', 'url': 'https://github.com/Arnav210/Jarvis/issues/1',
                             'labels': [{'name': 'P1'}], 'assignees': [{'login': 'someone'}], 'updatedAt': '2026-12-07T18:39:12Z'}])
        data = mb.fetch(runner=gh, now=NOW)
        self.assertEqual(data['source'], 'issues')
        self.assertEqual(data['objectives'][0]['title'], 'Flask Integration Plan')
        self.assertEqual(data['objectives'][0]['bucket'], 'ready')
        self.assertEqual(data['objectives'][0]['priority'], 'P1')
        self.assertIsNone(data['completed'])
        self.assertEqual(gh.calls[1][1:3], ['issue', 'list'])

    def test_project_error_is_reported_when_both_fail(self):
        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, stdout='', stderr='To get started with GitHub CLI, please run: gh auth login')
        with self.assertRaises(mb.BoardError) as caught:
            mb.fetch(runner=runner, now=NOW)
        self.assertIn('gh auth login', mb.failure_message(caught.exception))
        with patch.dict(mb.os.environ, {'JARVIS_GH': ''}), patch.object(mb.shutil, 'which', return_value=None):
            with self.assertRaises(mb.BoardError) as caught:
                mb.fetch(runner=runner)
        self.assertIn('not installed', mb.failure_message(caught.exception))

    def test_untrusted_text_is_bounded_and_links_are_github_only(self):
        evil = project_item('x' * 500 + '\x1b[31m', 'Todo', 'P1', 9)
        evil['content']['url'] = 'javascript:alert(1)'
        item = mb.fetch(runner=FakeGh(project=[evil, 'junk', {'title': ''}]), now=NOW)['objectives']
        self.assertEqual(len(item), 1)
        self.assertLessEqual(len(item[0]['title']), mb.MAX_TITLE)
        self.assertNotIn('\x1b', item[0]['title'])
        self.assertEqual(item[0]['url'], '')
        with self.assertRaises(mb.BoardError):
            mb.from_project(['not', 'a', 'board'])

    def test_cache_is_used_when_github_is_unreachable(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'board.json'
            gh = FakeGh(project=[project_item('Ship gestures', 'In Progress', 'P1', 2)])
            fresh = mb.board(runner=gh, now=NOW, path=path)
            self.assertFalse(fresh['stale'])
            # A fresh cache is reused without calling GitHub.
            again = mb.board(runner=None, now=NOW, path=path, max_age=60)
            self.assertEqual(again['objectives'][0]['title'], 'Ship gestures')
            self.assertEqual(len(gh.calls), 1)

            def offline(command, **kwargs):
                raise subprocess.TimeoutExpired(command, 1)
            stale = mb.board(runner=offline, now=NOW, path=path)
            self.assertTrue(stale['stale'])
            self.assertIn('last sync', mb.spoken(stale, NOW))
            with self.assertRaises(mb.BoardError):
                mb.board(runner=offline, now=NOW, path=Path(folder) / 'missing.json')

    def test_spoken_summary_and_page_commentary(self):
        data = mb.fetch(runner=FakeGh(project=[
            project_item('Fix camera crash', 'Blocked', 'P0', 4),
            project_item('Ship gestures', 'In Progress', 'P1', 2, updated='2026-12-07T08:00:00Z'),
            project_item('Write docs', 'Todo', 'P2', 1, updated='2026-11-01T08:00:00Z'),
            project_item('Polish board', 'Todo', 'P3', 5),
        ]), now=NOW)
        speech = mb.spoken(data, NOW)
        self.assertIn('4 open objectives.', speech)
        self.assertIn('Top priority: Fix camera crash, and it is blocked.', speech)
        self.assertIn('After that, Ship gestures and then Write docs.', speech)
        self.assertIn('1 item is blocked.', speech)
        self.assertIn('1 more on the board.', speech)
        page = mb.page_payload(data, NOW)
        self.assertIn('Unblock “Fix camera crash” first', page['remark'])
        self.assertIn('not moved in two weeks', page['remark'])
        notes = {item['title']: item['note'] for item in page['objectives']}
        self.assertIn('Blocked', notes['Fix camera crash'])
        self.assertIn('Momentum', notes['Ship gestures'])
        self.assertIn('36 days', notes['Write docs'])
        empty = {'objectives': [], 'counts': {}}
        self.assertIn('board is clear', mb.spoken(empty, NOW))
        self.assertIn('board is clear', mb.remark(empty, NOW))

    def test_present_speaks_and_opens_page(self):
        spoken, emitted = [], []
        data = mb.fetch(runner=FakeGh(project=[project_item('Ship gestures', 'In Progress', 'P1', 2)]), now=NOW)
        self.assertTrue(mb.present(spoken.append, lambda *a, **k: emitted.append(a), loader=lambda: data, opener=lambda: True))
        self.assertIn('Ship gestures', spoken[0])
        self.assertTrue(spoken[0].endswith('The full board is on screen.'))
        spoken.clear()

        def broken():
            raise mb.BoardError('authentication required')
        self.assertFalse(mb.present(spoken.append, lambda *a, **k: None, loader=broken, opener=lambda: self.fail('no page')))
        self.assertIn('gh auth login', spoken[0])

    def test_present_personal_greets_and_reads_assigned_tasks(self):
        spoken, emitted = [], []
        data = {'objectives': [mb.objective('Prepare lesson', assignees=['SoniDhenuva'])]}
        self.assertTrue(mb.present_personal(
            spoken.append, lambda *args, **kwargs: emitted.append(args), loader=lambda: data,
            identity_loader=lambda: {'login': 'SoniDhenuva', 'name': 'Soni'}))
        self.assertEqual(spoken, ['Hi Soni, your tasks today are: Prepare lesson.'])
        self.assertEqual(len(emitted), 1)

    def test_router_sends_board_phrases_to_the_board(self):
        with patch.object(assistant, 'load_state', return_value={'paused': False}), \
             patch.object(assistant, 'status_emit'), patch.object(assistant, 'speak'), \
             patch.object(assistant, 'present_board') as board, \
             patch.object(assistant, 'present_personal_board') as personal, patch.object(assistant, 'ask_ai') as ai, \
             patch.object(assistant, 'spotify_command') as spotify, \
             patch.object(assistant, 'run', side_effect=AssertionError('No external commands')):
            for phrase in ['What is on the board today, Jarvis?', "Hey Jarvis, what's on the board?", 'What are my priorities today?']:
                assistant.route(phrase)
            self.assertEqual(board.call_count, 3)
            assistant.route('Jarvis, what is on the mission board today?')
            personal.assert_called_once()
            assistant.route("Jarvis, what's on the team's mission board today?")
            self.assertEqual(board.call_count, 4)
            ai.assert_not_called(); spotify.assert_not_called()
            board.reset_mock()
            with patch.object(assistant, 'load_state', return_value={'paused': True}):
                assistant.route('What is on the board today, Jarvis?')
            board.assert_not_called()


if __name__ == '__main__':
    unittest.main()
