"""Per-browser training records for Jarvis onboarding.

The admin-managed NetBird PIN in front of the website is shared, so it cannot
tell learners apart, and no verified OCS identity reaches this server. Each
browser therefore gets an anonymous random token in an HttpOnly cookie, and its
progress is stored here, on the server, under the SHA-256 digest of that token.
The file never contains a usable token, and the browser never holds progress.

Limits, documented in docs/ONBOARDING.md: progress belongs to one browser
profile, clearing cookies or switching device starts training again, and the
records cannot name a student.

Follows the repository's state convention: a private JSON file under
$XDG_STATE_HOME/jarvis, replaced atomically. The server process is the only
writer apart from onboarding_admin.py; a lock serializes writes and the file's
mtime is checked so an administrator's reset is seen without a restart. Run one
server worker.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import threading

TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')  # secrets.token_urlsafe(32)


def default_path() -> Path:
    root = os.environ.get('JARVIS_WEB_STATE_DIR')
    if root:
        return Path(root) / 'onboarding.json'
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local' / 'state'))
    return state / 'jarvis' / 'web' / 'onboarding.json'


def now() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now().isoformat(timespec='seconds')


def empty_progress() -> dict:
    return {'completed': {}, 'hints': {}, 'attempts': {}, 'steps': {}, 'player': {}, 'sandbox': {}, 'unlocked_at': None}


def new_token() -> str:
    return secrets.token_urlsafe(32)


def record_id(token: str | None) -> str | None:
    """The stored key for a cookie token, or None if the token is malformed.

    Any well-formed token is accepted: an unknown one simply has no progress
    yet. Guessing another browser's 256-bit token is not practical, and a made
    up token gains nothing because completion is earned through the API.
    """
    if not token or not TOKEN.fullmatch(token):
        return None
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, path: Path | None = None, keep_days: int | None = None):
        self.path = Path(path) if path else default_path()
        days = os.environ.get('JARVIS_WEB_TRAINING_DAYS', '')
        self.keep_days = keep_days or (int(days) if days.isdigit() and int(days) > 0 else 180)
        self._lock = threading.RLock()
        self._data = None
        self._mtime = None

    # ------------------------------------------------------------ file access
    def _read(self) -> dict:
        try:
            mtime = self.path.stat().st_mtime_ns
        except FileNotFoundError:
            if self._data is None:
                self._data = {'version': 2, 'records': {}}
            return self._data
        if self._data is None or mtime != self._mtime:
            value = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(value, dict) or not isinstance(value.get('records'), dict):
                raise RuntimeError(f'Onboarding state at {self.path} is unreadable or from an older version; '
                                   'move it aside instead of letting the server overwrite it.')
            self._data, self._mtime = value, mtime
        return self._data

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        os.chmod(temporary, 0o600)
        temporary.replace(self.path)
        self._data, self._mtime = data, self.path.stat().st_mtime_ns

    def _prune(self, data: dict) -> None:
        """Forget records nobody has used for keep_days, so the file stays small."""
        cutoff = (now() - timedelta(days=self.keep_days)).isoformat(timespec='seconds')
        data['records'] = {key: value for key, value in data['records'].items() if value.get('last_seen', '') >= cutoff}

    # --------------------------------------------------------------- progress
    def progress(self, key: str) -> dict:
        with self._lock:
            record = self._read()['records'].get(key)
            progress = deepcopy(record['progress']) if record else empty_progress()
        for name, value in empty_progress().items():
            progress.setdefault(name, deepcopy(value))
        return progress

    def update_progress(self, key: str, change) -> dict:
        """Apply change(progress) atomically and return the new progress.

        A record is written only once a browser does something, so visits that
        never start training leave nothing behind.
        """
        with self._lock:
            data = deepcopy(self._read())
            self._prune(data)
            record = data['records'].setdefault(key, {'created_at': now_iso(), 'progress': empty_progress()})
            record['last_seen'] = now_iso()
            progress = record['progress']
            for name, value in empty_progress().items():
                progress.setdefault(name, deepcopy(value))
            change(progress)
            self._write(data)
            return deepcopy(progress)

    # ----------------------------------------------------------- administration
    def records(self) -> list[dict]:
        with self._lock:
            data = self._read()
            return [{'id': key[:12], 'created_at': value.get('created_at'), 'last_seen': value.get('last_seen'),
                     'completed_tasks': len(value.get('progress', {}).get('completed', {})),
                     'unlocked_at': value.get('progress', {}).get('unlocked_at')}
                    for key, value in sorted(data['records'].items(), key=lambda item: item[1].get('last_seen', ''))]

    def find(self, prefix: str) -> str | None:
        """Resolve the short id shown to learners and in `list` to a full key."""
        prefix = (prefix or '').strip().lower()
        if not re.fullmatch(r'[0-9a-f]{6,64}', prefix):
            return None
        with self._lock:
            matches = [key for key in self._read()['records'] if key.startswith(prefix)]
        return matches[0] if len(matches) == 1 else None

    def reset_progress(self, key: str) -> bool:
        with self._lock:
            data = deepcopy(self._read())
            if key not in data['records']:
                return False
            data['records'][key]['progress'] = empty_progress()
            self._write(data)
            return True

    def delete(self, key: str) -> bool:
        with self._lock:
            data = deepcopy(self._read())
            if data['records'].pop(key, None) is None:
                return False
            self._write(data)
            return True
