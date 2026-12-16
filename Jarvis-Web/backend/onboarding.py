"""Guided onboarding and the completion gate for the Jarvis website.

Flow: OCS Jarvis page -> admin-managed NetBird PIN (outside this server) ->
/onboarding -> / (dashboard). This module adds no password or account: the
NetBird PIN already controls who reaches the site. It decides only whether this
browser has finished training.

Every path is denied by default unless access_level() lists it as public or
training-only, so routes added to server.py later are protected automatically.
Completion is decided here from the server-side mission catalog and recorded
progress. The browser sends answers, typed commands, clicks, and sandbox
actions; it never sends or receives completion decisions it could forge, and it
never receives answer keys. Learner input is matched as text and never executed,
except in the Linux Lab, where it is typed into that learner's own sandboxed
training shell (linux_lab.py) and never runs on the server itself.
"""
from __future__ import annotations

import hmac
import os
from pathlib import Path
import posixpath
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

import linux_lab
import onboarding_commands as commands
import onboarding_fixtures as fixtures
from onboarding_missions import MISSIONS, REQUIRED_TASKS, TASKS, pick_targets, public_task, validate_catalog
from onboarding_store import Store, new_token, now_iso, record_id

FRONTEND_DIR = Path(__file__).resolve().parent.parent / 'frontend'
COOKIE = 'jarvis_training'
COOKIE_DAYS = 400  # browsers cap cookie lifetime near this; the store prunes idle records sooner
SERVICE_HEADER = 'x-jarvis-service-token'
# Read-only endpoints used by src/jarvis/assistant/room_info.py for spoken
# room answers. A configured service token may read these and nothing else.
SERVICE_PATHS = frozenset({'/api/occupancy', '/api/capture-status'})
NO_STORE = {'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'}
VIEWS = ('original', 'overlay')

validate_catalog()


class Settings:
    def __init__(self, store=None, service_token=None, cookie_secure=None, dev_reset=None):
        env = os.environ
        self.store = store or Store()
        token = env.get('JARVIS_WEB_SERVICE_TOKEN', '') if service_token is None else service_token
        self.service_token = token if len(token) >= 24 else ''
        self.cookie_secure = env.get('JARVIS_WEB_COOKIE_SECURE') == '1' if cookie_secure is None else cookie_secure
        self.dev_reset = env.get('JARVIS_WEB_DEV_RESET') == '1' if dev_reset is None else dev_reset


SETTINGS: Settings | None = None


def settings() -> Settings:
    global SETTINGS
    if SETTINGS is None:
        SETTINGS = Settings()
    return SETTINGS


def configure(**values) -> Settings:
    """Replace configuration (tests and local runs)."""
    global SETTINGS
    SETTINGS = Settings(**values)
    return SETTINGS


# ------------------------------------------------------------------ progress

def mission_states(progress):
    done = progress['completed']
    states, earlier_complete = [], True
    for mission in MISSIONS:
        complete = all(task['id'] in done for task in mission['tasks'])
        status = 'completed' if complete else 'current' if earlier_complete else 'locked'
        states.append((mission, status))
        earlier_complete = earlier_complete and complete
    return states


def is_unlocked(progress) -> bool:
    return all(task_id in progress['completed'] for task_id in REQUIRED_TASKS)


def summary(progress):
    states = mission_states(progress)
    return {'completed_missions': sum(s == 'completed' for _, s in states), 'total_missions': len(MISSIONS),
            'completed_tasks': sum(t in progress['completed'] for t in REQUIRED_TASKS),
            'total_tasks': len(REQUIRED_TASKS), 'unlocked': is_unlocked(progress),
            'remaining': [m['title'] for m, s in states if s != 'completed']}


def unlocked(key) -> bool:
    return key is not None and is_unlocked(settings().store.progress(key))


# -------------------------------------------------------------- access gate

def access_level(path: str) -> str:
    """public, training (onboarding pages and APIs), or unlocked (finished training)."""
    path = posixpath.normpath('/' + (path or '/').lstrip('/'))
    if path.startswith('/static/') and not path.lower().endswith(('.html', '.htm')):
        return 'public'
    if path == '/onboarding' or path.startswith('/api/onboarding/'):
        return 'training'
    return 'unlocked'


def cookie_value(headers, name):
    for part in headers.get('cookie', '').split(';'):
        key, _, value = part.strip().partition('=')
        if key == name:
            return value
    return None


def same_origin(headers) -> bool:
    """Refuse writes started by another site.

    Browsers send Sec-Fetch-Site and page scripts cannot change it, so it holds
    even when the NetBird proxy rewrites Host. Older clients fall back to
    comparing Origin with the Host or X-Forwarded-Host the proxy passes on.
    """
    site = headers.get('sec-fetch-site')
    if site:
        return site in {'same-origin', 'none'}
    origin = headers.get('origin')
    if not origin:
        return True
    return urlsplit(origin).netloc in {headers.get('host'), headers.get('x-forwarded-host')}


class AccessGate:
    """Pure ASGI middleware, so streaming responses pass through untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        headers = {k.decode('latin-1').lower(): v.decode('latin-1') for k, v in scope.get('headers', [])}
        method = scope['method']
        if method == 'OPTIONS':
            return await self.app(scope, receive, send)
        if method not in {'GET', 'HEAD'} and not same_origin(headers):
            return await JSONResponse({'detail': 'Cross-site request refused.'}, 403, headers=NO_STORE)(scope, receive, send)
        path = posixpath.normpath('/' + scope['path'].lstrip('/'))
        level = access_level(path)
        if level == 'public':
            return await self.app(scope, receive, send)
        config = settings()
        supplied = headers.get(SERVICE_HEADER, '')
        if (path in SERVICE_PATHS and method in {'GET', 'HEAD'} and config.service_token and supplied
                and hmac.compare_digest(supplied.encode(), config.service_token.encode())):
            return await self.app(scope, receive, send)
        key = record_id(cookie_value(headers, COOKIE))
        scope.setdefault('state', {})['training'] = key
        if level == 'training' or unlocked(key):
            return await self.app(scope, receive, send)
        if path.startswith(('/api/', '/runs/')):
            response = JSONResponse({'detail': 'Finish Jarvis training to unlock this.', 'onboarding': '/onboarding'},
                                    403, headers=NO_STORE)
        else:
            response = RedirectResponse('/onboarding', 303)
        return await response(scope, receive, send)


router = APIRouter()


def training(request: Request) -> str:
    key = getattr(request.state, 'training', None)
    if not key:
        raise HTTPException(403, 'Open /onboarding to start training in this browser.')
    return key


# -------------------------------------------------------------------- pages

@router.get('/onboarding', include_in_schema=False)
def onboarding_page(request: Request):
    response = FileResponse(FRONTEND_DIR / 'onboarding.html', headers={'Cache-Control': 'no-store'})
    if record_id(request.cookies.get(COOKIE)) is None:
        # A new anonymous training record for this browser. Nothing is stored
        # until the learner does something.
        response.set_cookie(COOKIE, new_token(), max_age=COOKIE_DAYS * 86400, httponly=True,
                            secure=settings().cookie_secure, samesite='lax', path='/')
    return response


@router.get('/api/onboarding/status')
def status(request: Request):
    key = training(request)
    return JSONResponse({**summary(settings().store.progress(key)), 'record': key[:12]}, headers=NO_STORE)


# --------------------------------------------------------------- the journey

def player_of(progress, task_id):
    return dict(progress['player'].get(task_id) or {'state': 'stopped', 'song': None})


def hints_of(task, count):
    hints = task['hints'][:count]
    return [linux_lab.render(h) for h in hints] if task['kind'] == 'shell' else hints


def catalog(key):
    progress = settings().store.progress(key)
    missions = []
    for mission, status_name in mission_states(progress):
        tasks = []
        for task in mission['tasks']:
            value = public_task(task)
            value['completed'] = task['id'] in progress['completed']
            value['hints'] = hints_of(task, progress['hints'].get(task['id'], 0))
            if task['kind'] == 'shell':
                for name in ('goal', 'instruction', 'example', 'start'):
                    if name in value:
                        value[name] = linux_lab.render(value[name])
                value['commands'] = [[linux_lab.render(term), linux_lab.render(meaning)]
                                     for term, meaning in value.get('commands', [])]
            if task['kind'] == 'command':
                value['step'] = min(progress['steps'].get(task['id'], 0), len(task['steps']))
                value['player'] = player_of(progress, task['id'])
            if task['kind'] == 'compare':
                value['captures'] = {side: fixtures.public_capture(task[side], with_changes=False) for side in ('before', 'after')}
                value['reveal'] = reveal(task) if value['completed'] else None
            if task['kind'] == 'pick':
                value['preview'] = {**task['preview'], 'captures': [fixtures.card(c) for c in task['preview']['captures']]}
            tasks.append(value)
        missions.append({'id': mission['id'], 'title': mission['title'], 'summary': mission['summary'],
                         'final': bool(mission.get('final')), 'lab': bool(mission.get('lab')),
                         'status': status_name, 'tasks': tasks,
                         'done': sum(t['completed'] for t in tasks)})
    return {'missions': missions, 'progress': summary(progress), 'record': key[:12], 'dev_reset': settings().dev_reset}


@router.get('/api/onboarding/missions')
def get_missions(request: Request):
    return JSONResponse(catalog(training(request)), headers=NO_STORE)


def available_task(key, task_id):
    if task_id not in TASKS:
        raise HTTPException(404, 'Unknown activity.')
    mission, task = TASKS[task_id]
    progress = settings().store.progress(key)
    if dict((m['id'], s) for m, s in mission_states(progress))[mission['id']] == 'locked':
        raise HTTPException(409, 'Finish the earlier missions first.')
    return mission, task, progress


@router.post('/api/onboarding/tasks/{task_id}/hint')
def reveal_hint(task_id: str, request: Request):
    key = training(request)
    _, task, _ = available_task(key, task_id)

    def change(progress):
        progress['hints'][task_id] = min(progress['hints'].get(task_id, 0) + 1, len(task['hints']))

    count = settings().store.update_progress(key, change)['hints'][task_id]
    return JSONResponse({'hints': hints_of(task, count), 'more': count < len(task['hints'])}, headers=NO_STORE)


# Sandbox: a server-side model of the dashboard's capture archive, shared by
# the activities of one mission so the archive stays as the learner left it.

def sandbox_key(mission, task):
    return f"{mission['id']}:{task['set']}"


def sandbox_of(progress, mission, task):
    state = dict(progress['sandbox'].get(sandbox_key(mission, task), {}))
    state.setdefault('filter', False)
    state.setdefault('view', 'original')
    state.setdefault('capture', None)
    state.setdefault('detection', None)
    follow_latest(task, state)
    return state


def visible_captures(task, state):
    """Daily captures, newest first, like /api/latest and app.js visibleRuns()."""
    day = reversed(fixtures.SETS[task['set']])
    return [c for c in day if not state['filter'] or fixtures.has_changes(c)]


def follow_latest(task, state):
    """Like app.js: when no shown capture is selected, select the newest shown."""
    shown = visible_captures(task, state)
    if state['capture'] not in shown:
        state.update(capture=shown[0] if shown else None, detection=None)


def sandbox_view(task, state, message=''):
    ids = fixtures.SETS[task['set']]
    shown = visible_captures(task, state)
    events = 'events' in task['tools']
    capture = fixtures.public_capture(state['capture'], with_changes=events) if state['capture'] else None
    selected = None
    if capture and state['detection']:
        selected = next((d for d in capture['detections'] if f"{d['category']} {d['number']}" == state['detection']), None)
    cards = [fixtures.card(c) for c in shown]
    if not events:
        cards = [{'id': c['id'], 'time': c['time']} for c in cards]
    return {'captures': cards, 'shown': len(shown), 'total': len(ids), 'filter': state['filter'],
            'view': state['view'], 'capture': capture, 'detection': selected, 'message': message, 'tools': task['tools']}


@router.get('/api/onboarding/tasks/{task_id}/sandbox')
def get_sandbox(task_id: str, request: Request):
    key = training(request)
    mission, task, progress = available_task(key, task_id)
    if task['kind'] != 'archive':
        raise HTTPException(404, 'This activity has no sample archive.')
    return JSONResponse(sandbox_view(task, sandbox_of(progress, mission, task)), headers=NO_STORE)


class SandboxAction(BaseModel):
    action: str = Field(pattern='^(open|view|select|clear|hit|filter)$')
    capture: str | None = Field(None, max_length=16)
    view: str | None = Field(None, pattern='^(original|overlay)$')
    detection: int | None = Field(None, ge=0, le=64)
    x: int | None = Field(None, ge=0, le=fixtures.WIDTH)
    y: int | None = Field(None, ge=0, le=fixtures.HEIGHT)
    enabled: bool | None = None


def apply_action(task, state, body):
    """Change the sandbox like the dashboard would. Returns a note for the learner."""
    if body.action == 'open':
        if body.capture not in visible_captures(task, state):
            raise HTTPException(400, 'That capture is not in this list.')
        state.update(capture=body.capture, detection=None)
    elif body.action == 'view':
        if body.view is None:
            raise HTTPException(400, 'Choose Photo or Detection overlay.')
        # app.js setView() clears the selected object.
        state.update(view=body.view, detection=None)
    elif body.action in {'select', 'hit'}:
        if not state['capture']:
            raise HTTPException(400, 'Open a capture first.')
        if body.action == 'select':
            chosen = next((d for d in fixtures.detections(state['capture']) if d['id'] == body.detection), None)
            if chosen is None:
                raise HTTPException(400, 'That object is not in this capture.')
        else:
            if body.x is None or body.y is None:
                raise HTTPException(400, 'Choose a point in the picture.')
            chosen = fixtures.hit(state['capture'], body.x, body.y)
            if chosen is None:
                state['detection'] = None
                return 'No selected-category mask at this point. Try another object or choose from the list.'
        state['detection'] = f"{chosen['category']} {chosen['number']}"
    elif body.action == 'clear':
        state['detection'] = None
    elif body.action == 'filter':
        state['filter'] = bool(body.enabled)
        follow_latest(task, state)
    return ''


def check_archive(task, state):
    """A message for the first unmet requirement, or '' if all are met."""
    expect = task['expect']
    if 'filter' in expect and state['filter'] != expect['filter']:
        return 'Turn on “Captures with changes only” first.' if expect['filter'] else 'Turn the filter off first.'
    if 'capture' in expect:
        if not state['capture']:
            return 'Open a capture first.'
        if state['capture'] != expect['capture']:
            return f"The {fixtures.CAPTURES[state['capture']]['time']} capture isn’t the one this asks for."
    if expect.get('view') == 'overlay' and state['view'] != 'overlay':
        return 'Switch to Detection overlay.'
    if 'detection' in expect:
        if not state['detection']:
            return 'Select an object in the picture or the object list.'
        if state['detection'] != expect['detection']:
            chosen = fixtures.detection_by_label(state['capture'], state['detection'])
            return f"{state['detection'].capitalize()} is {chosen['position'][0].lower() + chosen['position'][1:]}. Try another."
    return ''


def record(key, mission, task_id, passed, extra=None):
    """Count an attempt, store any changes, and return the new progress."""
    def change(progress):
        progress['attempts'][task_id] = progress['attempts'].get(task_id, 0) + 1
        if extra:
            extra(progress)
        if passed:
            progress['completed'].setdefault(task_id, now_iso())
        if is_unlocked(progress) and not progress.get('unlocked_at'):
            progress['unlocked_at'] = now_iso()
    return settings().store.update_progress(key, change)


def outcome(progress, mission, task_id, result):
    states = dict((m['id'], s) for m, s in mission_states(progress))
    result['task_completed'] = task_id in progress['completed']
    result['mission_completed'] = states[mission['id']] == 'completed'
    result['progress'] = summary(progress)
    return JSONResponse(result, headers=NO_STORE)


@router.post('/api/onboarding/tasks/{task_id}/sandbox')
def sandbox_action(task_id: str, body: SandboxAction, request: Request):
    key = training(request)
    mission, task, progress = available_task(key, task_id)
    if task['kind'] != 'archive':
        raise HTTPException(404, 'This activity has no sample archive.')
    state = sandbox_of(progress, mission, task)
    message = apply_action(task, state, body)
    problem = check_archive(task, state)
    # Activities made only of actions finish the moment they are done. A wrong
    # object choice gets feedback straight away; other steps stay quiet.
    passed = not problem and not task.get('fields') and task_id not in progress['completed']
    if not message and problem and body.action in {'select', 'hit'} and 'detection' in task['expect'] \
            and state['capture'] == task['expect'].get('capture'):
        message = problem

    def save(progress):
        progress['sandbox'][sandbox_key(mission, task)] = state

    if passed:
        progress = record(key, mission, task_id, True, save)
    else:
        progress = settings().store.update_progress(key, save)
    view = sandbox_view(task, state, message)
    view['status'] = 'completed' if passed else 'try_again' if message else 'working'
    return outcome(progress, mission, task_id, view)


class Attempt(BaseModel):
    command: str | None = Field(None, max_length=400)
    target: str | None = Field(None, max_length=40)
    answers: dict[str, str] | None = None


def grade_fields(task, answers):
    results, passed = [], True
    for field in task.get('fields', []):
        chosen = (answers or {}).get(field['id'])
        if chosen not in {o['id'] for o in field['options']}:
            results.append({'field': field['id'], 'status': 'missing', 'message': 'Choose an answer.'})
            passed = False
        elif chosen == task['answers'][field['id']]:
            results.append({'field': field['id'], 'status': 'correct', 'message': 'Correct.'})
        else:
            note = task.get('feedback', {}).get(field['id'], {}).get(chosen, 'Not this one. Look again.')
            results.append({'field': field['id'], 'status': 'try_again', 'message': note})
            passed = False
    return passed, results


def pick_feedback(task, target):
    feedback = task['feedback']
    if target in feedback:
        note = feedback[target]
    else:
        prefixes = [p for p in feedback if p.endswith('-') and target.startswith(p)]
        note = feedback[max(prefixes, key=len)] if prefixes else 'Not that one. Look again.'
    bar = next((b for b in task['preview']['bars'] if b.get('id') == target), None)
    capture = fixtures.CAPTURES.get(target.removeprefix('capture-'))
    return note.format(time=bar['time'] if bar else capture['time'] if capture else '')


def reveal(task):
    """After a comparison is solved, show what Jarvis actually recorded."""
    changes = fixtures.CAPTURES[task['after']]['changes'] or []
    return [dict(c) for c in changes]


@router.post('/api/onboarding/tasks/{task_id}/attempt')
def attempt(task_id: str, body: Attempt, request: Request):
    key = training(request)
    mission, task, progress = available_task(key, task_id)
    result = {'task_id': task_id, 'status': 'try_again', 'message': '', 'fields': [], 'reply': '',
              'simulated': False, 'step': None, 'player': None, 'reveal': None}
    passed, extra = False, None
    kind = task['kind']
    if kind == 'pick':
        if body.target not in pick_targets(task):
            raise HTTPException(400, 'Choose something in the sample dashboard.')
        passed = body.target in task['accept']
        result['message'] = 'Yes, that’s it.' if passed else pick_feedback(task, body.target)
    elif kind == 'command':
        if body.command is None:
            raise HTTPException(400, 'Type a command.')
        steps = task['steps']
        step = progress['steps'].get(task_id, 0)
        if step >= len(steps):
            step = 0  # Practising again after completion starts a fresh run.
        player = player_of(progress, task_id)
        check = commands.check_step(body.command, steps[step], playing=player['state'] == 'playing')
        if check['passed']:
            player = ({'state': 'playing', 'song': steps[step]['song']} if steps[step]['intent'] == 'spotify_play'
                      else {'state': 'stopped', 'song': player['song']})
        step_after = step + 1 if check['passed'] else step
        passed = step_after >= len(steps)
        result.update(message=check['message'], reply=check['reply'], simulated=True, step=step_after, player=player)
        if check['passed'] and not passed:
            result['status'] = 'in_progress'

        def extra(progress):
            progress['steps'][task_id] = step_after
            progress['player'][task_id] = player
    elif kind == 'compare':
        passed, result['fields'] = grade_fields(task, body.answers)
        result['message'] = 'Correct.' if passed else 'Not yet. Check the answer marked below.'
    elif kind == 'shell':
        # Graded from the learner's sandboxed shell and workspace, never from
        # anything the browser claims (see linux_lab.check).
        passed, result['message'], result['fields'] = linux_lab.check(task, key, body.answers)
    else:
        problem = check_archive(task, sandbox_of(progress, mission, task))
        if problem:
            result['message'] = problem
        else:
            passed, result['fields'] = grade_fields(task, body.answers)
            result['message'] = 'Correct.' if passed else 'Your capture is right. Check the answer marked below.'
    progress = record(key, mission, task_id, passed, extra)
    if passed:
        result['status'] = 'completed'
        if kind == 'compare':
            result['reveal'] = reveal(task)
    return outcome(progress, mission, task_id, result)


@router.get('/api/onboarding/fixtures/{capture_id}.svg')
def fixture_image(capture_id: str, view: str = 'original', highlight: int | None = None):
    if capture_id not in fixtures.CAPTURES or view not in VIEWS:
        raise HTTPException(404, 'Unknown sample capture.')
    return Response(fixtures.render_svg(capture_id, view, highlight), media_type='image/svg+xml',
                    headers={**NO_STORE, 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'"})


@router.post('/api/onboarding/reset')
def reset(request: Request):
    """Development and testing only; enabled with JARVIS_WEB_DEV_RESET=1."""
    if not settings().dev_reset:
        raise HTTPException(404, 'Not found')
    key = training(request)
    settings().store.update_progress(key, lambda progress: progress.clear())
    return JSONResponse({'reset': True}, headers=NO_STORE)


def install(app):
    app.include_router(router)
    app.include_router(linux_lab.router)
    app.add_middleware(AccessGate)
