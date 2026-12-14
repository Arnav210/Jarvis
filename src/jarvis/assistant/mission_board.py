"""Mission board: open GitHub project items read through `gh`, ranked and narrated.

Read-only. Jarvis never creates, edits, moves or closes issues. Board text is
treated as data: it is spoken and displayed, never executed or sent to AI.
"""
from __future__ import annotations

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

MAX_ITEMS = 200
MAX_TITLE = 160
TOP_COUNT = 3
STALE_DAYS = 14
GH_TIMEOUT = 25

DONE = {'done', 'closed', 'complete', 'completed', 'shipped', 'merged', 'finished', "won't do", 'wont do'}
REVIEW = {'in review', 'review', 'under review', 'needs review', 'ready for review'}
ACTIVE = {'in progress', 'doing', 'active', 'started', 'working'} | REVIEW
BLOCKED = {'blocked', 'on hold', 'waiting'}
READY = {'todo', 'to do', 'ready', 'up next', 'next', 'planned'}
STATUS_RANK = {'active': 0, 'blocked': 1, 'ready': 2, 'backlog': 3}
STATUS_LABEL = {'active': 'In progress', 'blocked': 'Blocked', 'ready': 'Ready', 'backlog': 'Backlog'}
PRIORITY_WORDS = {'urgent': 0, 'critical': 0, 'highest': 0, 'high': 1, 'medium': 2, 'normal': 2,
                  'mid': 2, 'low': 3, 'lowest': 4}
NO_PRIORITY = 9

OPENERS = (
    'Here is the board.',
    'Board reviewed.',
    'I have been through the board.',
    'Mission board, at your service.',
)


class BoardError(RuntimeError):
    pass


def settings():
    owner = os.environ.get('JARVIS_BOARD_OWNER', 'Arnav210')
    number = os.environ.get('JARVIS_BOARD_NUMBER', '3')
    return {
        'owner': owner,
        'number': number,
        'repo': os.environ.get('JARVIS_BOARD_REPO', 'Arnav210/Jarvis'),
        'project_url': f'https://github.com/users/{owner}/projects/{number}',
        'page_url': os.environ.get('JARVIS_BOARD_PAGE', 'http://127.0.0.1:8000/board'),
    }


def cache_path():
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local' / 'state'))
    return state / 'jarvis' / 'mission-board.json'


def is_board_request(text):
    """Normalized lowercase text, as the router passes it."""
    return bool(re.fullmatch(
        r"(?:hey )?(?:jarvis )?(?:(?:can|could|would) you )?(?:please )?"
        r"(?:"
        r"what(?:'s| s| is) (?:on )?(?:the |my |our )?(?:mission |project |kanban |github )?board(?: (?:for )?today)?"
        r"|(?:show|open|pull up|bring up|read|give)(?: me)? (?:the |my |our )?(?:mission |project |kanban |github )?board"
        r"|what(?:'s| s| is| are) (?:the |my |our )?(?:active |current |top )?(?:objectives|priorities)(?: (?:for )?today)?"
        r"|(?:show|give|read)(?: me)? (?:the |my |our )?(?:active |current |top )?(?:objectives|priorities)"
        r")(?: (?:for )?today)?(?: jarvis)?(?: please)?", text))


def is_team_board_request(text):
    """Explicit team wording always requests the existing shared board."""
    return bool(re.fullmatch(
        r"(?:hey )?(?:jarvis )?(?:(?:can|could|would) you )?(?:please )?"
        r"(?:"
        r"what(?:'s| s| is) (?:on )?(?:the )?(?:team(?:'s|s)?|our) (?:mission )?board(?: (?:for )?today)?"
        r"|(?:show|open|pull up|bring up|read|give)(?: me)? (?:the )?(?:team(?:'s|s)?|our) (?:mission )?board"
        r")(?: (?:for )?today)?(?: jarvis)?(?: please)?", text))


def is_personal_board_request(text):
    """Personal mission-board phrases are distinct from the shared team board."""
    return bool(re.fullmatch(
        r"(?:hey )?(?:jarvis )?(?:(?:can|could|would) you )?(?:please )?"
        r"(?:"
        r"what(?:'s| s| is) (?:on )?(?:the )?mission board(?: (?:for )?today)?"
        r"|what(?:'s| s| is) (?:on )?my (?:mission )?board(?: (?:for )?today)?"
        r"|(?:show|open|pull up|bring up|read|give)(?: me)? my mission board"
        r"|what are my tasks(?: (?:for )?today)?"
        r")(?: (?:for )?today)?(?: jarvis)?(?: please)?", text))


# ----- reading the board ------------------------------------------------------

def run_gh(args, *, runner=None):
    runner = runner or subprocess.run
    gh = os.environ.get('JARVIS_GH') or shutil.which('gh')
    if not gh:
        raise BoardError('GitHub CLI is not installed')
    try:
        result = runner([gh, *args], capture_output=True, text=True, timeout=GH_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BoardError('GitHub did not respond in time') from error
    if result.returncode:
        message = (result.stderr or '').strip().splitlines()
        raise BoardError(message[-1] if message else 'GitHub CLI returned an error')
    try:
        return json.loads(result.stdout)
    except ValueError as error:
        raise BoardError('GitHub returned unreadable data') from error


def text_value(value, limit=MAX_TITLE):
    if not isinstance(value, str):
        return ''
    value = ' '.join(''.join(c if c.isprintable() else ' ' for c in value).split())
    return value[:limit - 1] + '…' if len(value) > limit else value


def field(item, *names):
    """gh flattens custom fields to lowercase keys; match loosely."""
    wanted = {re.sub(r'[^a-z]', '', name) for name in names}
    for key, value in item.items():
        if re.sub(r'[^a-z]', '', str(key).lower()) in wanted and isinstance(value, (str, int, float)):
            return str(value)
    return ''


def status_bucket(status):
    value = status.strip().lower()
    if not value:
        return 'backlog'
    if value in DONE:
        return 'done'
    for bucket, words in (('active', ACTIVE), ('blocked', BLOCKED), ('ready', READY)):
        if value in words or any(word in value for word in words if len(word) > 4):
            return bucket
    return 'backlog'


def priority_rank(priority, labels=()):
    candidates = [priority] + [label for label in labels if re.search(r'priority|^p\d$|urgent|critical', label, re.I)]
    for candidate in candidates:
        value = candidate.strip().lower()
        if not value:
            continue
        number = re.search(r'\bp\s*([0-4])\b', value)
        if number:
            return int(number.group(1))
        for word, rank in PRIORITY_WORDS.items():
            if re.search(rf'\b{word}\b', value):
                return rank
    return NO_PRIORITY


def priority_label(rank):
    return '' if rank == NO_PRIORITY else f'P{rank}'


def parse_time(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return stamp if stamp.tzinfo else None
    except ValueError:
        return None


def names(values):
    out = []
    for value in values if isinstance(values, list) else []:
        if isinstance(value, dict):
            value = value.get('login') or value.get('name')
        if isinstance(value, str) and value:
            out.append(text_value(value, 60))
    return out


def objective(title, *, number=None, url='', kind='Issue', status='', priority='', labels=(),
              assignees=(), updated=None, repository=''):
    labels = list(labels)
    bucket = status_bucket(status)
    rank = priority_rank(priority, labels)
    return {
        'title': title, 'number': number if isinstance(number, int) else None,
        'url': url if isinstance(url, str) and url.startswith('https://github.com/') else '',
        'kind': kind, 'repository': repository, 'status': text_value(status, 40) or STATUS_LABEL[bucket if bucket != 'done' else 'backlog'],
        'bucket': bucket, 'priority': priority_label(rank), 'priority_rank': rank,
        'labels': labels, 'assignees': list(assignees),
        'updated': updated.isoformat() if updated else None,
    }


def from_project(data):
    items = data.get('items') if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise BoardError('GitHub returned an unexpected board format')
    out = []
    for item in items[:MAX_ITEMS]:
        if not isinstance(item, dict):
            continue
        content = item.get('content') if isinstance(item.get('content'), dict) else {}
        title = text_value(item.get('title') or content.get('title'))
        if not title:
            continue
        kind = {'DraftIssue': 'Draft', 'PullRequest': 'Pull request'}.get(content.get('type'), 'Issue')
        out.append(objective(
            title, number=content.get('number'), url=content.get('url', ''), kind=kind,
            status=field(item, 'status'), priority=field(item, 'priority'),
            labels=names(item.get('labels')), assignees=names(item.get('assignees')),
            updated=parse_time(item.get('updatedAt') or content.get('updatedAt')),
            repository=text_value(content.get('repository'), 80)))
    return out


def from_issues(data):
    if not isinstance(data, list):
        raise BoardError('GitHub returned an unexpected issue format')
    out = []
    for issue in data[:MAX_ITEMS]:
        if not isinstance(issue, dict) or not text_value(issue.get('title')):
            continue
        labels = names(issue.get('labels'))
        # Plain issues carry no board column; treat them as ready, not in progress.
        out.append(objective(
            text_value(issue['title']), number=issue.get('number'), url=issue.get('url', ''),
            status='Todo', labels=labels, assignees=names(issue.get('assignees')),
            updated=parse_time(issue.get('updatedAt'))))
    return out


def rank(objectives):
    open_items = [item for item in objectives if item['bucket'] != 'done']
    oldest = datetime.min.replace(tzinfo=timezone.utc)

    def key(item):
        updated = parse_time(item['updated']) or oldest
        return (item['priority_rank'], STATUS_RANK[item['bucket']], -updated.timestamp(), item['title'].lower())

    return sorted(open_items, key=key)


def fetch(*, runner=None, now=None):
    """Prefer the project board; fall back to open repository issues."""
    config = settings()
    now = now or datetime.now(timezone.utc)
    try:
        data = run_gh(['project', 'item-list', config['number'], '--owner', config['owner'],
                       '--format', 'json', '--limit', str(MAX_ITEMS)], runner=runner)
        items, source = from_project(data), 'project'
    except BoardError as project_error:
        try:
            data = run_gh(['issue', 'list', '--repo', config['repo'], '--state', 'open', '--limit', str(MAX_ITEMS),
                           '--json', 'number,title,url,labels,assignees,updatedAt'], runner=runner)
        except BoardError:
            raise project_error from None
        items, source = from_issues(data), 'issues'
    ranked = rank(items)
    completed = sorted(
        (item for item in items if item['bucket'] == 'done'),
        key=lambda item: parse_time(item['updated']) or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    ) if source == 'project' else None
    return {
        'source': source, 'fetched_at': now.isoformat(), 'project_url': config['project_url'],
        'objectives': ranked, 'completed': completed, 'total': len(ranked),
        'counts': {bucket: sum(1 for item in ranked if item['bucket'] == bucket) for bucket in STATUS_RANK},
        'stale': False,
    }


def github_identity(*, runner=None):
    profile = run_gh(['api', 'user'], runner=runner)
    if not isinstance(profile, dict):
        raise BoardError('GitHub returned an unexpected user profile')
    login = text_value(profile.get('login'), 60)
    if not login:
        raise BoardError('GitHub user profile did not include a login')
    name = text_value(profile.get('name'), 80) or login
    name = re.sub(r'([a-z])([A-Z])', r'\1 \2', name).split()[0]
    return {'login': login, 'name': name}


def personal_objectives(data, login):
    login = login.casefold()
    return [item for item in data.get('objectives', [])
            if item.get('kind') == 'Issue'
            and any(str(assignee).casefold() == login for assignee in item.get('assignees', []))]


def save_cache(board, path=None):
    path = Path(path or cache_path())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(board, ensure_ascii=False, indent=1), encoding='utf-8')
        temporary.replace(path)
    except OSError:
        pass


def load_cache(path=None):
    try:
        board = json.loads(Path(path or cache_path()).read_text(encoding='utf-8'))
        return board if isinstance(board, dict) and isinstance(board.get('objectives'), list) else None
    except (OSError, ValueError):
        return None


def board(*, runner=None, now=None, max_age=0, path=None):
    """Live board when possible; otherwise the last saved one, marked stale."""
    now = now or datetime.now(timezone.utc)
    cached = load_cache(path)
    if cached and max_age and 'completed' in cached:
        fetched = parse_time(cached.get('fetched_at'))
        if fetched and 0 <= (now - fetched).total_seconds() < max_age:
            return cached
    try:
        fresh = fetch(runner=runner, now=now)
    except BoardError as error:
        if not cached:
            raise
        cached.update(stale=True, error=str(error))
        return cached
    save_cache(fresh, path)
    return fresh


# ----- the Jarvis touch -------------------------------------------------------

def age_days(item, now):
    updated = parse_time(item.get('updated'))
    return None if updated is None else max(0, (now - updated).days)


def plural(count, word):
    return f'{count} {word}' if count == 1 else f'{count} {word}s'


def item_note(item, now):
    """A short aside shown beside one objective."""
    days = age_days(item, now)
    if item['bucket'] == 'blocked':
        return 'Blocked. Worth unsticking before anything new.'
    if item['priority_rank'] == 0:
        return 'Top priority. Everything else can wait.'
    if days is not None and days >= STALE_DAYS:
        return f'Untouched for {days} days. Gathering dust, I am afraid.'
    if item['bucket'] == 'active' and days is not None and days <= 1:
        return 'Moving. Momentum looks good.'
    if item['bucket'] == 'active':
        return 'Already underway.'
    if not item['assignees'] and item['bucket'] == 'ready':
        return 'Ready, and nobody has claimed it yet.'
    return ''


def remark(data, now=None):
    """One line of commentary for the top of the board page."""
    now = now or datetime.now(timezone.utc)
    items = data.get('objectives') or []
    if not items:
        return 'The board is clear. Either everything is finished, or someone has been very quiet.'
    counts = data.get('counts') or {}
    first = items[0]
    lead = f'Start with “{first["title"]}”'
    if first['bucket'] == 'active':
        lead = f'Keep pushing on “{first["title"]}”'
    elif first['bucket'] == 'blocked':
        lead = f'Unblock “{first["title"]}” first'
    extra = []
    if counts.get('active', 0) > 3:
        extra.append(f'{counts["active"]} things in progress at once is ambitious. Finish one before starting another')
    stale = sum(1 for item in items if (age_days(item, now) or 0) >= STALE_DAYS)
    if stale:
        extra.append(f'{plural(stale, "objective")} {"has" if stale == 1 else "have"} not moved in two weeks')
    line = f'{plural(len(items), "open objective")}. {lead}.'
    return line + (' ' + '. '.join(extra) + '.' if extra else '')


def spoken(data, now=None):
    now = now or datetime.now(timezone.utc)
    items = data.get('objectives') or []
    stale_note = ''
    if data.get('stale'):
        fetched = parse_time(data.get('fetched_at'))
        when = fetched.astimezone().strftime('%B %d at %I:%M %p').replace(' 0', ' ') if fetched else 'earlier'
        stale_note = f' I cannot reach GitHub right now, so this is from my last sync, {when}.'
    if not items:
        return 'The board is clear. Either everything is finished, or someone has been very quiet.' + stale_note
    opener = OPENERS[now.toordinal() % len(OPENERS)]
    counts = data.get('counts') or {}
    parts = [opener + stale_note, f'{plural(len(items), "open objective")}.']
    top = items[:TOP_COUNT]
    first = top[0]
    state = {'active': ', already in progress', 'blocked': ', and it is blocked'}.get(first['bucket'], '')
    parts.append(f'Top priority: {first["title"]}{state}.')
    if len(top) > 1:
        rest = [item['title'] for item in top[1:]]
        parts.append('After that, ' + (' and then '.join(rest)) + '.')
    if counts.get('blocked'):
        parts.append(f'{plural(counts["blocked"], "item")} {"is" if counts["blocked"] == 1 else "are"} blocked.')
    if len(items) > TOP_COUNT:
        parts.append(f'{len(items) - TOP_COUNT} more on the board.')
    return ' '.join(parts)


def spoken_personal(items, name):
    name = text_value(name, 60) or 'there'
    if not items:
        return f'Hi {name}, you have no open GitHub issues assigned to you on the mission board today.'
    titles = [item['title'] for item in items[:TOP_COUNT]]
    message = f'Hi {name}, your tasks today are: ' + '; '.join(titles) + '.'
    if len(items) > TOP_COUNT:
        message += f' You have {len(items) - TOP_COUNT} more open issues assigned to you.'
    return message


def failure_message(error):
    text = str(error)
    if 'not installed' in text:
        return 'I cannot read the board. The GitHub command line tool is not installed on this machine.'
    if re.search(r'auth|login|token|scope|permission|403|401', text, re.I):
        return 'I cannot read the board. GitHub needs me signed in with project access. Run gh auth login on the Jarvis computer.'
    return 'I cannot reach the mission board right now, and I have no saved copy yet.'


def page_payload(data, now=None):
    now = now or datetime.now(timezone.utc)
    out = dict(data)
    out['remark'] = remark(data, now)
    out['objectives'] = []
    for item in data.get('objectives') or []:
        status = item['status'].strip().lower()
        column = item['bucket']
        if column == 'blocked':
            column = 'active'
        elif column == 'active' and any(label in status for label in REVIEW):
            column = 'review'
        out['objectives'].append(dict(item, column=column, note=item_note(item, now),
                                      age_days=age_days(item, now)))
    return out


# ----- voice command ----------------------------------------------------------

def open_page(url=None):
    from jarvis.ui.jarvis_status import desktop_env
    env = desktop_env()
    if not (env.get('DISPLAY') or env.get('WAYLAND_DISPLAY')):
        return False
    try:
        subprocess.Popen(['gio', 'open', url or settings()['page_url']], env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def present(speak, emit, *, loader=None, opener=None):
    emit('action', 'Reading the mission board from GitHub.',
         activity_caption='Reading the mission board', activity_step='board', model_pending='0')
    try:
        data = (loader or board)()
    except BoardError as error:
        speak(failure_message(error))
        return False
    shown = (opener or open_page)()
    message = spoken(data)
    if shown:
        message += ' The full board is on screen.'
    speak(message)
    return True


def present_personal(speak, emit, *, loader=None, identity_loader=None):
    emit('action', 'Reading your assigned mission-board issues from GitHub.',
         activity_caption='Reading your mission-board tasks', activity_step='board', model_pending='0')
    try:
        data = (loader or board)()
        identity = (identity_loader or github_identity)()
    except BoardError as error:
        speak(failure_message(error))
        return False
    speak(spoken_personal(personal_objectives(data, identity['login']), identity['name']))
    return True


def main():
    parser = argparse.ArgumentParser(description='Print the ranked mission board without speech.')
    parser.add_argument('--json', action='store_true', help='print the page payload as JSON')
    args = parser.parse_args()
    try:
        data = board()
    except BoardError as error:
        print(failure_message(error))
        return 1
    if args.json:
        print(json.dumps(page_payload(data), ensure_ascii=False, indent=2))
        return 0
    print(spoken(data))
    print()
    for index, item in enumerate(page_payload(data)['objectives'], 1):
        tag = ' '.join(filter(None, [item['priority'], item['status']]))
        number = f'#{item["number"]} ' if item['number'] else ''
        print(f'{index:02d}  [{tag}] {number}{item["title"]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
