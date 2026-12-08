"""Learner accounts, sessions, and onboarding progress.

Follows the repository's state convention: a private JSON file under
$XDG_STATE_HOME/jarvis (see jarvis_assistant.update_state), replaced atomically.
Passwords are stored as scrypt hashes and sessions only as SHA-256 digests of
their random tokens, so the file never contains a usable credential.

The server process is the only writer apart from onboarding_admin.py; a lock
serializes writes within the process and the file's mtime is checked so an
administrator's reset is seen without a restart. Run one server worker.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time

USERNAME = re.compile(r'[a-z0-9][a-z0-9._-]{2,31}')
MIN_PASSWORD, MAX_PASSWORD = 8, 128
SCRYPT = {'n': 2 ** 14, 'r': 8, 'p': 1}


def default_path() -> Path:
    root = os.environ.get('JARVIS_WEB_STATE_DIR')
    if root:
        return Path(root) / 'onboarding.json'
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local' / 'state'))
    return state / 'jarvis' / 'web' / 'onboarding.json'


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def empty_progress() -> dict:
    return {'completed': {}, 'hints': {}, 'attempts': {}, 'steps': {}, 'sandbox': {}, 'unlocked_at': None}


def normalize_username(value: str) -> str | None:
    value = (value or '').strip().lower()
    return value if USERNAME.fullmatch(value) else None


def hash_password(password: str, salt: bytes | None = None) -> dict:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **SCRYPT)
    return {'salt': salt.hex(), 'hash': digest.hex(), **SCRYPT}


def password_matches(password: str, record: dict) -> bool:
    try:
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(record['salt']), dklen=32,
                                n=record['n'], r=record['r'], p=record['p'])
    except (KeyError, ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), record.get('hash', ''))


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, path: Path | None = None, session_seconds: int | None = None):
        self.path = Path(path) if path else default_path()
        hours = os.environ.get('JARVIS_WEB_SESSION_HOURS', '')
        self.session_seconds = session_seconds or (int(hours) * 3600 if hours.isdigit() and int(hours) > 0 else 7 * 24 * 3600)
        self._lock = threading.RLock()
        self._data = None
        self._mtime = None
        # Equalize timing for unknown usernames.
        self._dummy = hash_password(secrets.token_hex(8))

    # ------------------------------------------------------------ file access
    def _read(self) -> dict:
        try:
            mtime = self.path.stat().st_mtime_ns
        except FileNotFoundError:
            if self._data is None:
                self._data = {'version': 1, 'learners': {}, 'sessions': {}}
            return self._data
        if self._data is None or mtime != self._mtime:
            value = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(value, dict) or not isinstance(value.get('learners'), dict):
                raise RuntimeError(f'Onboarding state at {self.path} is unreadable; refusing to overwrite it.')
            value.setdefault('sessions', {})
            self._data, self._mtime = value, mtime
        return self._data

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        os.chmod(temporary, 0o600)
        temporary.replace(self.path)
        self._data, self._mtime = data, self.path.stat().st_mtime_ns

    # --------------------------------------------------------------- learners
    def create_learner(self, username: str, password: str) -> str:
        name = normalize_username(username)
        if name is None:
            raise ValueError('Use 3–32 lowercase letters, numbers, dots, dashes, or underscores.')
        if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
            raise ValueError(f'Use a password of {MIN_PASSWORD}–{MAX_PASSWORD} characters.')
        record = hash_password(password)
        with self._lock:
            data = deepcopy(self._read())
            if name in data['learners']:
                raise ValueError('That learner ID is already registered. Sign in instead.')
            data['learners'][name] = {'password': record, 'created_at': now_iso(), 'progress': empty_progress()}
            self._write(data)
        return name

    def verify(self, username: str, password: str) -> str | None:
        name = normalize_username(username)
        with self._lock:
            learner = self._read()['learners'].get(name) if name else None
        record = learner['password'] if learner else self._dummy
        ok = password_matches(password or '', record)
        return name if ok and learner else None

    def exists(self, username: str) -> bool:
        with self._lock:
            return username in self._read()['learners']

    def learners(self) -> list[dict]:
        with self._lock:
            data = self._read()
            return [{'username': name, 'created_at': value.get('created_at'),
                     'completed_tasks': len(value.get('progress', {}).get('completed', {})),
                     'unlocked_at': value.get('progress', {}).get('unlocked_at')}
                    for name, value in sorted(data['learners'].items())]

    def delete_learner(self, username: str) -> bool:
        with self._lock:
            data = deepcopy(self._read())
            if data['learners'].pop(username, None) is None:
                return False
            data['sessions'] = {k: v for k, v in data['sessions'].items() if v.get('user') != username}
            self._write(data)
            return True

    # --------------------------------------------------------------- sessions
    def create_session(self, username: str) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            data = deepcopy(self._read())
            current = time.time()
            data['sessions'] = {k: v for k, v in data['sessions'].items() if v.get('expires', 0) > current}
            data['sessions'][token_digest(token)] = {'user': username, 'expires': current + self.session_seconds}
            self._write(data)
        return token

    def session_user(self, token: str | None) -> str | None:
        if not token or len(token) > 128:
            return None
        with self._lock:
            data = self._read()
            session = data['sessions'].get(token_digest(token))
            if not session or session.get('expires', 0) <= time.time():
                return None
            user = session.get('user')
            return user if user in data['learners'] else None

    def delete_session(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            data = deepcopy(self._read())
            if data['sessions'].pop(token_digest(token), None) is not None:
                self._write(data)

    # --------------------------------------------------------------- progress
    def progress(self, username: str) -> dict:
        with self._lock:
            learner = self._read()['learners'].get(username)
            progress = deepcopy(learner['progress']) if learner else empty_progress()
        for key, value in empty_progress().items():
            progress.setdefault(key, deepcopy(value))
        return progress

    def update_progress(self, username: str, change) -> dict:
        """Apply change(progress) atomically and return the new progress."""
        with self._lock:
            data = deepcopy(self._read())
            learner = data['learners'].get(username)
            if learner is None:
                raise KeyError(username)
            progress = learner.setdefault('progress', empty_progress())
            for key, value in empty_progress().items():
                progress.setdefault(key, deepcopy(value))
            change(progress)
            self._write(data)
            return deepcopy(progress)

    def reset_progress(self, username: str) -> bool:
        with self._lock:
            data = deepcopy(self._read())
            if username not in data['learners']:
                return False
            data['learners'][username]['progress'] = empty_progress()
            self._write(data)
            return True
