"""Login, guided onboarding, and the access gate for the Jarvis website.

Flow: /login -> /onboarding -> / (dashboard). Every path is denied by default
unless access_level() lists it as public or onboarding-only, so routes added to
server.py later are protected automatically.

Completion is decided here from the server-side mission catalog and recorded
progress. The browser only sends answers, typed commands, and sandbox actions;
it never sends or receives completion decisions it could forge, and it never
receives answer keys. Learner input is matched as text and never executed.
"""
from __future__ import annotations

from collections import defaultdict, deque
import hmac
import os
from pathlib import Path
import posixpath
import time
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

import onboarding_commands as commands
import onboarding_fixtures as fixtures
from onboarding_missions import MISSIONS, REQUIRED_TASKS, TASKS, public_task, validate_catalog
from onboarding_store import Store, now_iso

FRONTEND_DIR = Path(__file__).resolve().parent.parent / 'frontend'
COOKIE = 'jarvis_session'
SERVICE_HEADER = 'x-jarvis-service-token'
# Read-only endpoints used by src/jarvis/assistant/room_info.py for spoken
# room answers. A configured service token may read these and nothing else.
SERVICE_PATHS = frozenset({'/api/occupancy', '/api/capture-status'})
PUBLIC_PATHS = frozenset({'/login', '/logout', '/api/auth/login', '/api/auth/register',
                          '/api/auth/logout', '/api/auth/session'})
NO_STORE = {'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'}

validate_catalog()


class Settings:
    def __init__(self, store=None, enrollment_code=None, service_token=None, cookie_secure=None, dev_reset=None):
        env = os.environ
        self.store = store or Store()
        code = env.get('JARVIS_WEB_ENROLLMENT_CODE', '') if enrollment_code is None else enrollment_code
        self.enrollment_code = code if len(code) >= 8 else ''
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
    """Replace configuration (tests and the admin tool)."""
    global SETTINGS
    SETTINGS = Settings(**values)
    LIMITER.failures.clear()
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
    completed = [m for m, s in states if s == 'completed']
    return {'completed_missions': len(completed), 'total_missions': len(MISSIONS),
            'completed_tasks': sum(t in progress['completed'] for t in REQUIRED_TASKS),
            'total_tasks': len(REQUIRED_TASKS), 'unlocked': is_unlocked(progress),
            'remaining': [m['title'] for m, s in states if s != 'completed']}


def learner_unlocked(username) -> bool:
    return is_unlocked(settings().store.progress(username))


# -------------------------------------------------------------- access gate

def access_level(path: str) -> str:
    """public, session (signed in), or unlocked (onboarding complete)."""
    path = posixpath.normpath('/' + (path or '/').lstrip('/'))
    if path in PUBLIC_PATHS:
        return 'public'
    if path.startswith('/static/') and not path.lower().endswith(('.html', '.htm')):
        return 'public'
    if path == '/onboarding' or path.startswith('/api/onboarding/'):
        return 'session'
    return 'unlocked'


def cookie_value(headers, name):
    for part in headers.get('cookie', '').split(';'):
        key, _, value = part.strip().partition('=')
        if key == name:
            return value
    return None


class AccessGate:
    """Pure ASGI middleware, so streaming responses pass through untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        headers = {k.decode('latin-1').lower(): v.decode('latin-1') for k, v in scope.get('headers', [])}
        method, path = scope['method'], scope['path']
        if method == 'OPTIONS':
            return await self.app(scope, receive, send)
        if method not in {'GET', 'HEAD'}:
            origin = headers.get('origin')
            if origin and urlsplit(origin).netloc != headers.get('host'):
                return await JSONResponse({'detail': 'Cross-site request refused.'}, 403, headers=NO_STORE)(scope, receive, send)
        level = access_level(path)
        if level == 'public':
            return await self.app(scope, receive, send)
        config = settings()
        normalized = posixpath.normpath('/' + path.lstrip('/'))
        supplied = headers.get(SERVICE_HEADER, '')
        if (normalized in SERVICE_PATHS and method in {'GET', 'HEAD'} and config.service_token and supplied
                and hmac.compare_digest(supplied.encode(), config.service_token.encode())):
            return await self.app(scope, receive, send)
        user = config.store.session_user(cookie_value(headers, COOKIE))
        wants_json = normalized.startswith(('/api/', '/runs/'))
        if user is None:
            if wants_json:
                response = JSONResponse({'detail': 'Sign in to use Jarvis.', 'login': '/login'}, 401, headers=NO_STORE)
            else:
                response = RedirectResponse('/login' + ('' if normalized == '/' else '?next=' + quote(normalized)), 303)
            return await response(scope, receive, send)
        scope.setdefault('state', {})['learner'] = user
        if level == 'session' or learner_unlocked(user):
            return await self.app(scope, receive, send)
        if wants_json:
            response = JSONResponse({'detail': 'Complete Jarvis training to unlock this.', 'onboarding': '/onboarding'}, 403, headers=NO_STORE)
        else:
            response = RedirectResponse('/onboarding', 303)
        return await response(scope, receive, send)


class Limiter:
    """Small in-memory brake on password guessing."""

    def __init__(self, limit=8, window=300):
        self.limit, self.window = limit, window
        self.failures = defaultdict(deque)

    def blocked(self, *keys):
        current = time.monotonic()
        for key in keys:
            entries = self.failures[key]
            while entries and current - entries[0] > self.window:
                entries.popleft()
            if len(entries) >= self.limit:
                return True
        return False

    def fail(self, *keys):
        for key in keys:
            self.failures[key].append(time.monotonic())


LIMITER = Limiter()
router = APIRouter()


def learner(request: Request) -> str:
    user = getattr(request.state, 'learner', None)
    if not user:
        raise HTTPException(401, 'Sign in to use Jarvis.')
    return user


def page(name):
    return FileResponse(FRONTEND_DIR / name, headers={'Cache-Control': 'no-store'})


# -------------------------------------------------------------------- pages

@router.get('/login', include_in_schema=False)
def login_page(request: Request):
    user = settings().store.session_user(request.cookies.get(COOKIE))
    if user:
        return RedirectResponse('/' if learner_unlocked(user) else '/onboarding', 303)
    return page('login.html')


@router.get('/onboarding', include_in_schema=False)
def onboarding_page():
    return page('onboarding.html')


@router.post('/logout', include_in_schema=False)
def logout_form(request: Request):
    settings().store.delete_session(request.cookies.get(COOKIE))
    response = RedirectResponse('/login', 303)
    response.delete_cookie(COOKIE, path='/')
    return response


# --------------------------------------------------------------------- auth

class Credentials(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class Registration(Credentials):
    enrollment_code: str = Field(max_length=256)


def start_session(username, status=200):
    config = settings()
    token = config.store.create_session(username)
    response = JSONResponse({'username': username, 'unlocked': learner_unlocked(username),
                             'next': '/' if learner_unlocked(username) else '/onboarding'}, status, headers=NO_STORE)
    response.set_cookie(COOKIE, token, max_age=config.store.session_seconds, httponly=True,
                        secure=config.cookie_secure, samesite='lax', path='/')
    return response


def client_key(request):
    return 'ip:' + (request.client.host if request.client else 'unknown')


@router.post('/api/auth/register')
def register(body: Registration, request: Request):
    config = settings()
    if not config.enrollment_code:
        raise HTTPException(503, 'New learner sign-up is not configured. Ask your teacher to set JARVIS_WEB_ENROLLMENT_CODE.')
    if LIMITER.blocked(client_key(request)):
        raise HTTPException(429, 'Too many attempts. Wait a few minutes and try again.')
    if not hmac.compare_digest(body.enrollment_code.encode(), config.enrollment_code.encode()):
        LIMITER.fail(client_key(request))
        raise HTTPException(403, 'That class code is not correct.')
    try:
        username = config.store.create_learner(body.username, body.password)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    return start_session(username, 201)


@router.post('/api/auth/login')
def login(body: Credentials, request: Request):
    keys = (client_key(request), 'user:' + body.username.strip().lower())
    if LIMITER.blocked(*keys):
        raise HTTPException(429, 'Too many attempts. Wait a few minutes and try again.')
    username = settings().store.verify(body.username, body.password)
    if username is None:
        LIMITER.fail(*keys)
        raise HTTPException(401, 'That learner ID and password do not match.')
    return start_session(username)


@router.post('/api/auth/logout')
def logout(request: Request):
    settings().store.delete_session(request.cookies.get(COOKIE))
    response = JSONResponse({'signed_out': True}, headers=NO_STORE)
    response.delete_cookie(COOKIE, path='/')
    return response


@router.get('/api/auth/session')
def session(request: Request):
    config = settings()
    user = config.store.session_user(request.cookies.get(COOKIE))
    return JSONResponse({'authenticated': bool(user), 'username': user,
                         'unlocked': bool(user) and learner_unlocked(user),
                         'registration_open': bool(config.enrollment_code)}, headers=NO_STORE)


# --------------------------------------------------------------- onboarding

def catalog(username):
    progress = settings().store.progress(username)
    missions = []
    for mission, status in mission_states(progress):
        tasks = []
        for task in mission['tasks']:
            value = public_task(task)
            value['completed'] = task['id'] in progress['completed']
            value['hints'] = task['hints'][:progress['hints'].get(task['id'], 0)]
            if task['kind'] == 'command':
                value['step'] = min(progress['steps'].get(task['id'], 0), len(task['steps']))
            tasks.append(value)
        missions.append({key: mission[key] for key in ('id', 'title', 'objective', 'explanation', 'example')}
                        | {'final': bool(mission.get('final')), 'status': status, 'tasks': tasks})
    return {'learner': username, 'missions': missions, 'progress': summary(progress),
            'dev_reset': settings().dev_reset}


@router.get('/api/onboarding/missions')
def get_missions(request: Request):
    return JSONResponse(catalog(learner(request)), headers=NO_STORE)


def available_task(username, task_id):
    if task_id not in TASKS:
        raise HTTPException(404, 'Unknown task.')
    mission, task = TASKS[task_id]
    progress = settings().store.progress(username)
    status = dict((m['id'], s) for m, s in mission_states(progress))[mission['id']]
    if status == 'locked':
        raise HTTPException(409, 'Finish the earlier missions first.')
    return mission, task, progress


@router.post('/api/onboarding/tasks/{task_id}/hint')
def reveal_hint(task_id: str, request: Request):
    username = learner(request)
    _, task, _ = available_task(username, task_id)

    def change(progress):
        progress['hints'][task_id] = min(progress['hints'].get(task_id, 0) + 1, len(task['hints']))

    progress = settings().store.update_progress(username, change)
    count = progress['hints'][task_id]
    return JSONResponse({'hints': task['hints'][:count], 'more': count < len(task['hints'])}, headers=NO_STORE)


# Sandbox: a server-side model of the dashboard's capture archive.

def sandbox_of(progress, task):
    state = dict(progress['sandbox'].get(task['id'], {}))
    state.setdefault('filter', False)
    state.setdefault('view', 'photo')
    state.setdefault('capture', None)
    state.setdefault('detection', None)
    return state


def visible_captures(task, state):
    ids = fixtures.SETS[task['set']]
    return [c for c in ids if not state['filter'] or fixtures.has_changes(c)]


def sandbox_view(task, state, message=''):
    ids = fixtures.SETS[task['set']]
    shown = visible_captures(task, state)
    capture = fixtures.public_capture(state['capture']) if state['capture'] else None
    selected = None
    if capture and state['detection']:
        selected = next((d for d in capture['detections'] if f"{d['category']} {d['number']}" == state['detection']), None)
    return {'captures': [fixtures.card(c) for c in shown], 'shown': len(shown), 'total': len(ids),
            'filter': state['filter'], 'view': state['view'], 'capture': capture,
            'detection': selected, 'message': message}


@router.get('/api/onboarding/tasks/{task_id}/sandbox')
def get_sandbox(task_id: str, request: Request):
    username = learner(request)
    _, task, progress = available_task(username, task_id)
    if task['kind'] != 'archive':
        raise HTTPException(404, 'This task has no training archive.')
    return JSONResponse(sandbox_view(task, sandbox_of(progress, task)), headers=NO_STORE)


class SandboxAction(BaseModel):
    action: str = Field(pattern='^(open|view|select|clear|hit|filter)$')
    capture: str | None = Field(None, max_length=16)
    view: str | None = Field(None, pattern='^(photo|overlay)$')
    detection: int | None = Field(None, ge=0, le=64)
    x: int | None = Field(None, ge=0, le=fixtures.WIDTH)
    y: int | None = Field(None, ge=0, le=fixtures.HEIGHT)
    enabled: bool | None = None


@router.post('/api/onboarding/tasks/{task_id}/sandbox')
def sandbox_action(task_id: str, body: SandboxAction, request: Request):
    username = learner(request)
    _, task, progress = available_task(username, task_id)
    if task['kind'] != 'archive':
        raise HTTPException(404, 'This task has no training archive.')
    state = sandbox_of(progress, task)
    message = ''
    if body.action == 'open':
        if body.capture not in visible_captures(task, state):
            raise HTTPException(400, 'That capture is not in this list.')
        state.update(capture=body.capture, detection=None)
    elif body.action == 'view':
        if body.view is None:
            raise HTTPException(400, 'Choose Photo or Detection overlay.')
        state.update(view=body.view, detection=None)
    elif body.action in {'select', 'hit'}:
        if not state['capture']:
            raise HTTPException(400, 'Open a capture first.')
        if body.action == 'select':
            chosen = next((d for d in fixtures.detections(state['capture']) if d['id'] == body.detection), None)
            if chosen is None:
                raise HTTPException(400, 'That detection is not in this capture.')
        else:
            if body.x is None or body.y is None:
                raise HTTPException(400, 'Choose a point in the picture.')
            chosen = fixtures.hit(state['capture'], body.x, body.y)
        if chosen is None:
            message = 'No detection at this point. Try another object or choose from the list.'
        else:
            state['detection'] = f"{chosen['category']} {chosen['number']}"
    elif body.action == 'clear':
        state['detection'] = None
    elif body.action == 'filter':
        state['filter'] = bool(body.enabled)
        shown = visible_captures(task, state)
        if state['capture'] not in shown:
            state.update(capture=shown[0] if shown else None, detection=None)

    def change(progress):
        progress['sandbox'][task_id] = state

    settings().store.update_progress(username, change)
    return JSONResponse(sandbox_view(task, state, message), headers=NO_STORE)


class Attempt(BaseModel):
    command: str | None = Field(None, max_length=400)
    answers: dict[str, str] | None = None


def grade_fields(task, answers):
    results, passed = [], True
    for field in task.get('fields', []):
        chosen = (answers or {}).get(field['id'])
        valid = {o['id'] for o in field['options']}
        if chosen not in valid:
            results.append({'field': field['id'], 'status': 'missing', 'message': 'Choose an answer.'})
            passed = False
        elif chosen == task['answers'][field['id']]:
            results.append({'field': field['id'], 'status': 'correct', 'message': 'Correct.'})
        else:
            note = task.get('feedback', {}).get(field['id'], {}).get(chosen, 'Not this one. Review the explanation and look again.')
            results.append({'field': field['id'], 'status': 'try_again', 'message': note})
            passed = False
    return passed, results


def check_archive(task, state):
    """Return a message for the first unmet requirement, or '' if all are met."""
    expect = task['expect']
    if expect.get('filter') and not state['filter']:
        return 'Turn on “Captures with changes only” first.'
    if 'capture' in expect:
        if not state['capture']:
            return 'Open a capture from Daily captures first.'
        if state['capture'] != expect['capture']:
            return f"The capture open now ({fixtures.CAPTURES[state['capture']]['time']}) is not the one this task describes."
    if expect.get('view') == 'overlay' and state['view'] != 'overlay':
        return 'Switch the picture to Detection overlay.'
    if 'detection' in expect:
        if not state['detection']:
            return 'Select a detection in the Object inspector.'
        if state['detection'] != expect['detection']:
            return f"{state['detection'].capitalize()} is selected. Check its position against the task and try another."
    return ''


@router.post('/api/onboarding/tasks/{task_id}/attempt')
def attempt(task_id: str, body: Attempt, request: Request):
    username = learner(request)
    mission, task, progress = available_task(username, task_id)
    result = {'task_id': task_id, 'status': 'try_again', 'message': '', 'fields': [], 'reply': '', 'step': None}
    passed = False
    step_after = None
    if task['kind'] == 'command':
        if body.command is None:
            raise HTTPException(400, 'Type a command.')
        steps = task['steps']
        step = progress['steps'].get(task_id, 0)
        if step >= len(steps):
            step = 0  # Practising again after completion starts a fresh run.
        check = commands.check_step(body.command, steps[step], playing=step > 0)
        result.update(message=check['message'], reply=check['reply'])
        step_after = step + 1 if check['passed'] else step
        passed = step_after >= len(steps)
        if check['passed'] and not passed:
            result['message'] = check['message'] + f' Step {step_after} of {len(steps)} done.'
            result['status'] = 'in_progress'
        result['step'] = step_after
    elif task['kind'] == 'form':
        passed, result['fields'] = grade_fields(task, body.answers)
        result['message'] = 'Completed.' if passed else 'Try again. Check the questions marked below.'
    else:
        state = sandbox_of(progress, task)
        problem = check_archive(task, state)
        if problem:
            result['message'] = 'Try again. ' + problem
        else:
            passed, result['fields'] = grade_fields(task, body.answers)
            result['message'] = 'Completed.' if passed else 'Your capture is right. Try again on the questions marked below.'

    def change(progress):
        progress['attempts'][task_id] = progress['attempts'].get(task_id, 0) + 1
        if step_after is not None:
            progress['steps'][task_id] = step_after
        if passed:
            progress['completed'].setdefault(task_id, now_iso())
        if is_unlocked(progress) and not progress.get('unlocked_at'):
            progress['unlocked_at'] = now_iso()

    progress = settings().store.update_progress(username, change)
    if passed:
        result['status'] = 'completed'
        if task['kind'] == 'command':
            result['message'] = check['message'] + ' Task completed.'
    states = dict((m['id'], s) for m, s in mission_states(progress))
    result['task_completed'] = task_id in progress['completed']
    result['mission_completed'] = states[mission['id']] == 'completed'
    result['progress'] = summary(progress)
    return JSONResponse(result, headers=NO_STORE)


@router.get('/api/onboarding/captures/{capture_id}')
def capture_detail(capture_id: str):
    if capture_id not in fixtures.CAPTURES:
        raise HTTPException(404, 'Unknown training capture.')
    return JSONResponse(fixtures.public_capture(capture_id), headers=NO_STORE)


@router.get('/api/onboarding/fixtures/{capture_id}.svg')
def fixture_image(capture_id: str, view: str = 'photo', highlight: int | None = None):
    if capture_id not in fixtures.CAPTURES or view not in {'photo', 'overlay'}:
        raise HTTPException(404, 'Unknown training capture.')
    return Response(fixtures.render_svg(capture_id, view, highlight), media_type='image/svg+xml',
                    headers={**NO_STORE, 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'"})


@router.post('/api/onboarding/reset')
def reset(request: Request):
    """Development and testing only; enabled with JARVIS_WEB_DEV_RESET=1."""
    if not settings().dev_reset:
        raise HTTPException(404, 'Not found')
    settings().store.reset_progress(learner(request))
    return JSONResponse({'reset': True}, headers=NO_STORE)


def install(app):
    app.include_router(router)
    app.add_middleware(AccessGate)
