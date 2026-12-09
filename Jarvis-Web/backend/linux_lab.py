"""Linux Lab: a real, isolated Linux shell per training record.

Each browser's training record gets its own workspace (a disposable copy of the
Jarvis tree, see linux_lab_workspace.py) and at most one interactive bash. The
shell runs inside bubblewrap with every namespace unshared, so it has:

* no network (a fresh, empty network namespace);
* a read-only /usr from the server and nothing else of the server's files: no
  other home folders, no /run sockets, no /sys, no classroom data or secrets;
* its own process list (pid namespace), hostname and IPC;
* only the learner's workspace writable, mounted as their home folder.

Resource limits come from a systemd user scope (process count, memory, CPU
share) and prlimit (file size, open files, no core dumps). If bubblewrap or
the limits cannot be applied, the lab reports itself unavailable instead of
running anything less isolated: there is no fallback to an unsandboxed shell.

The browser talks to the shell over plain HTTP: a streaming GET for output and
small POSTs for keystrokes and window size. Grading never trusts the browser:
the current directory comes from the shell process itself, programs are re-run
in a fresh sandbox against hidden reports, and answers are compared with
values computed from the workspace data.
"""
from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import queue
import random
import re
import secrets
import select
import shutil
import stat
import struct
import subprocess
import tempfile
import termios
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

import linux_lab_workspace as ws
from onboarding_store import default_path

LOG = logging.getLogger('jarvis.linux_lab')

NO_STORE = {'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'}
PROJECT_PATTERN = re.compile(r'/home/([a-z_][a-z0-9_-]{0,31})((?:/[A-Za-z0-9_][A-Za-z0-9._-]{0,63}){1,4})')

SESSION_LIMITS = ['-p', 'TasksMax=64', '-p', 'MemoryMax=256M', '-p', 'CPUQuota=50%']
PROGRAM_LIMITS = ['-p', 'TasksMax=16', '-p', 'MemoryMax=128M', '-p', 'CPUQuota=50%']
FILE_LIMITS = ['--fsize=16777216', '--nofile=256', '--core=0']
IDLE_SECONDS = 20 * 60
UNWATCHED_SECONDS = 2 * 60  # a shell shown in no browser this long may give its place to a new learner
LONGEST_SECONDS = 2 * 3600
WORKSPACE_BYTES = 64 * 1024 * 1024
WORKSPACE_ENTRIES = 5000
WORKSPACE_DAYS = 60
BUFFER_BYTES = 256 * 1024
STREAM_SECONDS = 240
PROGRAM_SECONDS = 4
OPTIONAL_ETC = ['/etc/ld.so.cache', '/etc/alternatives', '/etc/nanorc', '/etc/inputrc', '/etc/localtime',
                '/etc/terminfo', '/etc/magic', '/etc/mime.types']

BASHRC = r'''# Jarvis Linux Lab shell setup (read-only). Put your own settings in ~/.bashrc.
export HISTFILE="$HOME/.bash_history" HISTSIZE=5000 HISTFILESIZE=5000 HISTCONTROL=ignoredups
shopt -s histappend checkwinsize
mkdir -p "$HOME/.lab"
# Before each prompt: save history, remember the folder for the next shell, and
# tell the web page which folder this is (OSC 7), exactly as pwd would print it.
__lab_prompt() { history -a; printf '%s\n' "$PWD" > "$HOME/.lab/cwd"; printf '\e]7;file://jarvis-lab%s\a' "$PWD"; }
PROMPT_COMMAND=__lab_prompt
PS1='\[\e[1;36m\]\u@jarvis-lab\[\e[0m\]:\[\e[1;33m\]\w\[\e[0m\]\$ '
alias ls='ls --color=auto' grep='grep --color=auto'
if [ -r "$HOME/.lab/cwd" ]; then
  __lab_dir=$(head -c 4096 "$HOME/.lab/cwd"); [ -d "$__lab_dir" ] && cd -- "$__lab_dir"; unset __lab_dir
fi
if [ -x "$JARVIS_HOME/labs/training-watcher/run_sam.sh" ] && ! pgrep -f 'training-watcher/run_sam.sh' >/dev/null 2>&1; then
  ( setsid "$JARVIS_HOME/labs/training-watcher/run_sam.sh" >"$HOME/.lab/watcher.log" 2>&1 </dev/null & )
fi
[ -f "$HOME/.bashrc" ] && . "$HOME/.bashrc"
printf '\e[2mJarvis Linux Lab: your own practice copy of Jarvis is at %s.\nNothing here controls the classroom computer. Type exit to close this shell.\e[0m\n' "$JARVIS_HOME"
'''


class Config:
    def __init__(self, root=None, project=None, max_sessions=None, enabled=None):
        env = os.environ
        self.project = project or env.get('JARVIS_WEB_LAB_PROJECT') or '/home/learner/Jarvis'
        match = PROJECT_PATTERN.fullmatch(self.project)
        if not match or any(part in {'.', '..'} for part in self.project.split('/')):
            raise ValueError('JARVIS_WEB_LAB_PROJECT must look like /home/<user>/Jarvis')
        self.user = match.group(1)
        self.home = f'/home/{self.user}'
        self.relative = match.group(2).lstrip('/')
        self.root = Path(root or env.get('JARVIS_WEB_LAB_DIR') or default_path().parent / 'linux-lab')
        self.max_sessions = int(max_sessions or env.get('JARVIS_WEB_LAB_MAX_SESSIONS') or 8)
        self.enabled = (env.get('JARVIS_WEB_LAB', '1') != '0') if enabled is None else enabled


CONFIG: Config | None = None


def config() -> Config:
    global CONFIG
    if CONFIG is None:
        CONFIG = Config()
    return CONFIG


def configure(**values) -> Config:
    """Replace configuration (tests and local runs). Stops running shells."""
    global CONFIG, AVAILABLE
    stop_all()
    CONFIG = Config(**values)
    AVAILABLE = None
    return CONFIG


# --------------------------------------------------------------- sandboxing

def etc_files(cfg: Config) -> Path:
    """Read-only files the sandbox sees: a one-user passwd, group and bashrc."""
    folder = cfg.root / 'etc'
    folder.mkdir(parents=True, exist_ok=True)
    files = {'passwd': f'{cfg.user}:x:1000:1000:Jarvis learner:{cfg.home}:/bin/bash\n',
             'group': f'{cfg.user}:x:1000:\nnogroup:x:65534:\n', 'bashrc': BASHRC}
    for name, text in files.items():
        path = folder / name
        if not path.is_file() or path.read_text() != text:
            temporary = path.with_suffix('.tmp')
            temporary.write_text(text)
            temporary.replace(path)
    return folder


def bwrap(cfg: Config, home: Path, chdir: str | None = None) -> list[str]:
    etc = etc_files(cfg)
    args = ['bwrap', '--unshare-all', '--die-with-parent', '--cap-drop', 'ALL', '--ro-bind', '/usr', '/usr']
    for link in ('/bin', '/lib', '/lib64', '/sbin'):
        if os.path.islink(link):
            args += ['--symlink', os.readlink(link), link]
        elif os.path.isdir(link):
            args += ['--ro-bind', link, link]
    for path in OPTIONAL_ETC:
        args += ['--ro-bind-try', path, path]
    args += ['--ro-bind', str(etc / 'passwd'), '/etc/passwd', '--ro-bind', str(etc / 'group'), '/etc/group',
             '--ro-bind', str(etc / 'bashrc'), '/etc/jarvis-lab/bashrc',
             '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--bind', str(home), cfg.home,
             '--uid', '1000', '--gid', '1000', '--hostname', 'jarvis-lab', '--clearenv']
    environment = {'HOME': cfg.home, 'USER': cfg.user, 'LOGNAME': cfg.user, 'SHELL': '/bin/bash',
                   'PATH': '/usr/local/bin:/usr/bin:/bin', 'TERM': 'xterm-256color', 'LANG': 'C.UTF-8',
                   'JARVIS_HOME': cfg.project, 'EDITOR': 'nano', 'PAGER': 'less'}
    for name, value in environment.items():
        args += ['--setenv', name, value]
    return args + ['--chdir', chdir or cfg.home]


def limited(unit: str, limits: list[str], extra: list[str] | None = None) -> list[str]:
    scope = ['systemd-run', '--user', '--scope', '--quiet', '--collect', f'--unit={unit}', *limits, '--']
    return scope + ['prlimit', *FILE_LIMITS, *(extra or []), '--']


def unit_name(kind: str) -> str:
    return f'jarvis-lab-{kind}-{secrets.token_hex(6)}'


def stop_unit(unit: str) -> None:
    """Stop a shell's systemd scope (and anything still in it) in the background."""
    def run():
        try:
            subprocess.run(['systemctl', '--user', 'stop', unit + '.scope'], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            pass
    threading.Thread(target=run, name=f'stop-{unit}', daemon=True).start()


LAUNCH_QUEUE: queue.SimpleQueue = queue.SimpleQueue()
LAUNCHER: threading.Thread | None = None
LAUNCHER_LOCK = threading.Lock()


def launch(command: list[str], **options) -> subprocess.Popen:
    """Start a sandboxed process from one long-lived thread.

    bwrap --die-with-parent kills the sandbox when the *thread* that started it
    exits, not the website process. Request handlers run on pooled worker threads
    that are retired when idle, which would kill learners' shells at random, so
    every sandbox is started from this one thread, which lives as long as the website."""
    global LAUNCHER
    with LAUNCHER_LOCK:
        if not (LAUNCHER and LAUNCHER.is_alive()):
            LAUNCHER = threading.Thread(target=launcher, name='linux-lab-launcher', daemon=True)
            LAUNCHER.start()
    done, box = threading.Event(), {}

    def job():
        try:
            box['process'] = subprocess.Popen(command, **options)
        except BaseException as error:  # handed back to the caller below
            box['error'] = error
        finally:
            done.set()
    LAUNCH_QUEUE.put(job)
    done.wait()
    if 'error' in box:
        raise box['error']
    return box['process']


def launcher():
    while True:
        LAUNCH_QUEUE.get()()


AVAILABLE: tuple[bool, str, float] | None = None
AVAILABLE_LOCK = threading.Lock()


def availability() -> tuple[bool, str]:
    """(True, '') if isolated, limited shells work on this server; checked once, rechecked after failures."""
    global AVAILABLE
    cfg = config()
    if not cfg.enabled:
        return False, 'The Linux Lab is turned off on this server (JARVIS_WEB_LAB=0).'
    with AVAILABLE_LOCK:
        if AVAILABLE and (AVAILABLE[0] or time.monotonic() - AVAILABLE[2] < 60):
            return AVAILABLE[0], AVAILABLE[1]
        ok, reason = probe(cfg)
        AVAILABLE = (ok, reason, time.monotonic())
        return ok, reason


def probe(cfg: Config) -> tuple[bool, str]:
    for program, why in (('bwrap', 'bubblewrap (bwrap) is not installed on this server.'),
                         ('systemd-run', 'systemd-run is not available, so shell limits can’t be applied.'),
                         ('prlimit', 'prlimit is not available, so file limits can’t be applied.'),
                         ('setsid', 'setsid is not available.')):
        if not shutil.which(program):
            return False, why
    try:
        import PIL  # noqa: F401  (the sample pictures are drawn with Pillow)
    except ImportError:
        return False, 'Pillow is not installed for the website, so the sample workspace can’t be built.'
    try:
        cfg.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cfg.root) as folder:
            home = Path(folder)
            command = limited(unit_name('probe'), PROGRAM_LIMITS) + bwrap(cfg, home) + \
                ['/bin/sh', '-c', 'touch "$HOME/ok" && ! touch /usr/lab-probe 2>/dev/null']
            process = launch(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                _, stderr = process.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise
            if process.returncode != 0 or not (home / 'ok').exists():
                detail = (stderr.strip().splitlines() or ['no details'])[-1][:200]
                if 'systemd' in detail.lower() or 'bus' in detail.lower():
                    return False, f'Shell limits can’t be applied: this server has no systemd user session ({detail}).'
                return False, f'This server doesn’t allow isolated training shells ({detail}).'
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f'The isolated training shell could not start ({error}).'
    return True, ''


# --------------------------------------------------------------- workspaces

def record_folder(key: str, cfg: Config | None = None) -> Path:
    return (cfg or config()).root / 'workspaces' / hashlib.sha256(key.encode()).hexdigest()[:32]


def workspace(key: str) -> Path:
    return record_folder(key) / 'home'


TEMPLATE_LOCK = threading.Lock()


def template(cfg: Config) -> Path:
    name = ws.version() + '-' + hashlib.sha256(cfg.project.encode()).hexdigest()[:8]
    folder = cfg.root / 'templates' / name
    with TEMPLATE_LOCK:
        if not folder.is_dir():
            folder.parent.mkdir(parents=True, exist_ok=True)
            building = Path(tempfile.mkdtemp(dir=folder.parent, prefix='.building-'))
            try:
                ws.build(building / 'home', cfg.relative, cfg.project)
                building.rename(folder)
            except BaseException:
                shutil.rmtree(building, ignore_errors=True)
                raise
            for old in folder.parent.iterdir():
                if old != folder and not old.name.startswith('.'):
                    shutil.rmtree(old, ignore_errors=True)
    return folder / 'home'


def ensure_workspace(key: str) -> Path:
    home = workspace(key)
    if not home.is_dir():
        source = template(config())
        record_folder(key).mkdir(parents=True, exist_ok=True)
        partial = record_folder(key) / '.home-partial'
        shutil.rmtree(partial, ignore_errors=True)
        shutil.copytree(source, partial, symlinks=True)
        partial.rename(home)
    (record_folder(key) / 'last-used').write_text(str(int(time.time())))
    return home


def remove_workspace(key: str, cfg: Config | None = None) -> None:
    shutil.rmtree(record_folder(key, cfg), ignore_errors=True)


def prune_workspaces() -> None:
    """Delete workspaces nobody has opened for WORKSPACE_DAYS."""
    base = config().root / 'workspaces'
    cutoff = time.time() - WORKSPACE_DAYS * 86400
    try:
        folders = list(base.iterdir())
    except OSError:
        return
    active = {record_folder(key) for key in SESSIONS}
    for folder in folders:
        try:
            if folder not in active and (folder / 'last-used').stat().st_mtime < cutoff:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass


def usage(home: Path) -> tuple[int, int]:
    """(bytes, entries) under home, never following symbolic links."""
    total, entries, stack = 0, 0, [str(home)]
    while stack and total <= WORKSPACE_BYTES and entries <= WORKSPACE_ENTRIES:
        try:
            with os.scandir(stack.pop()) as items:
                for item in items:
                    entries += 1
                    info = item.stat(follow_symlinks=False)
                    total += info.st_blocks * 512 if hasattr(info, 'st_blocks') else info.st_size
                    if item.is_dir(follow_symlinks=False):
                        stack.append(item.path)
        except OSError:
            continue
    return total, entries


def safe_read(base: Path, relative: str, limit: int = 65536) -> bytes | None:
    """Read a regular file inside base without following any symbolic link."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0)
    fd = None
    try:
        fd = os.open(base, flags | os.O_DIRECTORY)
        parts = [p for p in relative.split('/') if p]
        if not parts or any(p in {'.', '..'} for p in parts):
            return None
        for part in parts[:-1]:
            next_fd = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        file_fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd)
        try:
            if not stat.S_ISREG(os.fstat(file_fd).st_mode):
                return None
            data = os.read(file_fd, limit + 1)
        finally:
            os.close(file_fd)
        return data if len(data) <= limit else None
    except OSError:
        return None
    finally:
        if fd is not None:
            os.close(fd)


# ----------------------------------------------------------------- sessions

class Session:
    def __init__(self, key: str, cols: int, rows: int):
        cfg = config()
        self.key, self.id, self.unit = key, secrets.token_hex(6), unit_name('shell')
        self.home = ensure_workspace(key)
        self.buffer, self.base, self.lock = bytearray(), 0, threading.Lock()
        self.started = self.active = time.monotonic()
        self.alive, self.note = True, ''
        # Browsers reading this shell's output now, and since when none has been.
        self.readers, self.unwatched_since = 0, self.started
        master, slave = os.openpty()
        set_size(master, cols, rows)
        command = ['setsid', '--ctty', *limited(self.unit, SESSION_LIMITS), *bwrap(cfg, self.home),
                   '/bin/bash', '--rcfile', '/etc/jarvis-lab/bashrc', '-i']
        try:
            self.process = launch(command, stdin=slave, stdout=slave, stderr=slave, close_fds=True)
        except OSError:
            os.close(master)
            raise
        finally:
            os.close(slave)
        os.set_blocking(master, False)
        # Only the pump thread closes the pty, and only after it has stopped
        # reading: a closed descriptor number is reused by the next openpty(),
        # and a reader still polling the old number would take a new shell's output.
        self.master, self.fd_lock = master, threading.Lock()
        LOG.info('Linux Lab shell %s started (process %s)', self.id, self.process.pid)
        threading.Thread(target=self.pump, name=f'linux-lab-{self.id}', daemon=True).start()

    def pump(self):
        master, why = self.master, 'stopped'
        while True:
            try:
                ready, _, _ = select.select([master], [], [], 0.5)
                if not ready:
                    if self.process.poll() is not None or not self.alive:
                        why = 'process exited'
                        break
                    continue
                data = os.read(master, 65536)
            except BlockingIOError:
                continue
            except OSError as error:
                why = f'terminal read ended ({error.strerror or error})'
                break
            if not data:
                why = 'terminal closed'
                break
            with self.lock:
                self.buffer += data
                extra = len(self.buffer) - BUFFER_BYTES
                if extra > 0:
                    del self.buffer[:extra]
                    self.base += extra
        if self.alive:
            # Not stopped by the website: the shell ended on its own (exit, or killed).
            try:
                code = self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                code = None
            LOG.log(logging.INFO if code == 0 else logging.WARNING,
                    'Linux Lab shell %s ended by itself: %s, exit status %s', self.id, why, code)
        self.finish('')
        with self.fd_lock:
            self.master = -1
            os.close(master)

    def use_fd(self, action):
        """Run action(fd) while the pty is open; None once it has closed."""
        with self.fd_lock:
            return action(self.master) if self.master >= 0 else None

    def finish(self, note: str):
        with self.lock:
            if not self.alive:
                return
            self.alive = False
            message = note or 'Shell closed.'
            self.buffer += f'\r\n\x1b[2m[{message} Press Enter to start a new shell.]\x1b[0m\r\n'.encode()
        try:
            self.process.kill()
        except OSError:
            pass
        stop_unit(self.unit)
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass

    def read_from(self, offset: int) -> tuple[bytes, int, bool]:
        with self.lock:
            start = min(max(offset, self.base), self.base + len(self.buffer))
            return bytes(self.buffer[start - self.base:]), self.base + len(self.buffer), self.alive

    def start_offset(self, offset: int) -> int:
        with self.lock:
            return min(max(offset, self.base), self.base + len(self.buffer))

    def write(self, data: bytes) -> bool:
        if not self.alive:
            return False
        self.active = time.monotonic()

        def send(fd):
            view = memoryview(data)
            deadline = time.monotonic() + 1
            while view:
                try:
                    view = view[os.write(fd, view):]
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        LOG.warning('Linux Lab shell %s: input not accepted for 1 second', self.id)
                        return False
                    time.sleep(0.01)
                except OSError as error:
                    LOG.warning('Linux Lab shell %s: input failed: %s', self.id, error)
                    return False
            return True
        sent = self.use_fd(send)
        if sent is None:
            LOG.warning('Linux Lab shell %s: input after its terminal closed', self.id)
        return bool(sent)


def set_size(fd: int, cols: int, rows: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))


SESSIONS: dict[str, Session] = {}
SESSIONS_LOCK = threading.Lock()
REAPER: threading.Thread | None = None


def live(key: str) -> Session | None:
    session = SESSIONS.get(key)
    return session if session and session.alive else None


def start(key: str, cols: int = 100, rows: int = 28) -> Session:
    ok, reason = availability()
    if not ok:
        raise HTTPException(503, reason)
    with SESSIONS_LOCK:
        session = live(key)
        if session:
            return session
        for other, item in list(SESSIONS.items()):
            if not item.alive:
                del SESSIONS[other]
        if len(SESSIONS) >= config().max_sessions and not make_room():
            raise HTTPException(503, 'All training terminals are in use. Try again in a few minutes.')
        prune_workspaces()
        session = SESSIONS[key] = Session(key, cols, rows)
    start_reaper()
    return session


def make_room(now: float | None = None) -> bool:
    """With every terminal taken, close the shell no browser has shown for longest
    (at least UNWATCHED_SECONDS: its tab was closed or left the lab). Files are kept.
    Called with SESSIONS_LOCK held."""
    now = time.monotonic() if now is None else now
    idle = [(s.unwatched_since, key) for key, s in SESSIONS.items()
            if s.alive and s.readers == 0 and now - s.unwatched_since >= UNWATCHED_SECONDS]
    if not idle:
        return False
    key = min(idle)[1]
    session = SESSIONS.pop(key)
    LOG.info('Linux Lab shell %s closed to make room for another learner', session.id)
    session.finish('Closed to make room for another learner while this terminal wasn’t open. Your files are kept.')
    return True


def stop(key: str, note: str = '') -> None:
    with SESSIONS_LOCK:
        session = SESSIONS.pop(key, None)
    if session:
        session.finish(note)


def stop_all() -> None:
    for key in list(SESSIONS):
        stop(key)


def start_reaper():
    global REAPER
    if REAPER and REAPER.is_alive():
        return
    REAPER = threading.Thread(target=reap_forever, name='linux-lab-reaper', daemon=True)
    REAPER.start()


def reap_forever():
    while SESSIONS:
        time.sleep(15)
        reap()


def reap(now: float | None = None):
    now = time.monotonic() if now is None else now
    for key, session in list(SESSIONS.items()):
        if not session.alive:
            with SESSIONS_LOCK:
                if SESSIONS.get(key) is session:
                    del SESSIONS[key]
        elif now - session.active > IDLE_SECONDS:
            stop_kept(session, 'Closed after 20 minutes without typing. Your files are kept.')
        elif now - session.started > LONGEST_SECONDS:
            stop_kept(session, 'Closed after 2 hours. Your files are kept.')
        else:
            size, entries = usage(session.home)
            if size > WORKSPACE_BYTES or entries > WORKSPACE_ENTRIES:
                stop_kept(session, 'Stopped: your workspace is over its 64 MB / 5000 file limit. '
                                   'Delete files you made, or use Reset workspace.')


def stop_kept(session: Session, note: str):
    """Stop a shell but keep it listed until its closing note has been streamed."""
    LOG.info('Linux Lab shell %s stopped: %s', session.id, note)
    session.finish(note)


# ------------------------------------------------------- inspecting a shell

def foreground(session: Session) -> tuple[str, str]:
    """('bash', cwd) when the shell is waiting for a command, else (program name, '').

    A command that is just finishing can leave the terminal pointing at a process
    group that is going away, so an unclear answer is retried for a moment."""
    for attempt in range(6):
        program, cwd = foreground_once(session)
        if program:
            return program, cwd
        time.sleep(0.08)
    return '', ''


def foreground_once(session: Session) -> tuple[str, str]:
    try:
        group = session.use_fd(os.tcgetpgrp)
    except OSError:
        return '', ''
    if not group:
        return '', ''
    # The group is named after its first process, which may already have exited
    # (the left side of a pipe); then any member still running names it.
    members = [group] + [pid for pid in descendants(session.process.pid) if pid != group and process_group(pid) == group]
    for pid in members:
        try:
            name = Path(f'/proc/{pid}/comm').read_text().strip()
        except OSError:
            continue
        if name != 'bash':
            return name, ''
        try:
            return 'bash', sandbox_path(os.readlink(f'/proc/{pid}/cwd'), session.home)
        except OSError:
            continue
    return '', ''


def shown_folder(session: Session, physical: str) -> str:
    """The folder as the learner's prompt and pwd show it.

    Grading uses the real folder from /proc, where links are resolved
    (Masks/latest becomes Masks/runs/<id>). The shell's last reported $PWD
    keeps the path the learner typed; it is used for messages only when it is
    the very same folder (same device and inode), otherwise the real path is."""
    cfg = config()
    inside = lambda path: path == cfg.home or path.startswith(cfg.home + '/')  # noqa: E731
    on_server = lambda path: str(session.home) + path[len(cfg.home):]  # noqa: E731
    raw = safe_read(session.home, '.lab/cwd', 4096)
    try:
        logical = raw.decode().strip() if raw else ''
        if logical and inside(logical) and inside(physical):
            here, there = os.stat(on_server(physical)), os.stat(on_server(logical))
            if (here.st_dev, here.st_ino) == (there.st_dev, there.st_ino):
                return logical
    except (OSError, UnicodeDecodeError):
        pass
    return physical


def process_group(pid: int) -> int | None:
    try:
        # Fields after the command name, which is in parentheses and may contain spaces.
        return int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[2])
    except (OSError, IndexError, ValueError):
        return None


def sandbox_path(path: str, home: Path) -> str:
    """Show a directory as the learner sees it inside the sandbox."""
    path = path.removesuffix(' (deleted)')
    host = str(home)
    if path == host or path.startswith(host + '/'):
        return config().home + path[len(host):]
    return path


def descendants(root: int) -> list[int]:
    found, stack = [], [root]
    while stack:
        pid = stack.pop()
        try:
            children = Path(f'/proc/{pid}/task/{pid}/children').read_text().split()
        except OSError:
            continue
        for child in children:
            found.append(int(child))
            stack.append(int(child))
    return found


def watcher_pids(session: Session) -> set[str]:
    """Process ids (as seen inside the sandbox) of the training watcher."""
    pids = set()
    for pid in descendants(session.process.pid):
        try:
            command = Path(f'/proc/{pid}/cmdline').read_bytes().replace(b'\0', b' ').decode(errors='replace')
            status = Path(f'/proc/{pid}/status').read_text()
        except OSError:
            continue
        if ws.WATCHER in command and 'sleep' not in command.split()[0]:
            inner = re.search(r'^NSpid:\s*(.*)$', status, re.M)
            if inner:
                pids.add(inner.group(1).split()[-1])
    return pids


def music_state(home: Path) -> dict:
    raw = safe_read(home, '.lab/music.json')
    try:
        value = json.loads(raw) if raw else {}
    except ValueError:
        value = {}
    track = value.get('track') if isinstance(value.get('track'), dict) else None
    log = value.get('log') if isinstance(value.get('log'), list) else []
    state = value.get('state') if value.get('state') in {'playing', 'paused', 'stopped'} else 'stopped'
    return {'state': state if track else 'stopped',
            'track': {'name': str(track.get('name', ''))[:80], 'artists': str(track.get('artists', ''))[:80]} if track else None,
            'log': [{'command': str(e.get('command', ''))[:120], 'result': str(e.get('result', ''))[:160], 'ok': bool(e.get('ok'))}
                    for e in log[-50:] if isinstance(e, dict)]}


# ---------------------------------------------------- running learner code

def hidden_reports(rng: random.Random) -> list[tuple[str, dict]]:
    """Reports the learner never sees. Ids change on every check."""
    def report(changes):
        return {'person_count': 0, 'person_count_method': 'sam3_score_0.50_no_overlap_filter',
                'observed_at': '2026-12-02T13:40:03.551208-08:00', 'current_capture': '2026-12-02_13-40-03_551208',
                'previous_capture': '2026-12-02_13-30-04_008112', 'changes': changes}

    def change(kind, message):
        return ws.event('2026-12-02T21:40:41.003318+00:00', kind, message, {})

    laptop, phone, chair, mini = rng.randint(6, 9), rng.randint(5, 8), rng.randint(1, 4), rng.randint(2, 3)
    before, after = rng.randint(1, 3), rng.randint(4, 7)
    return [
        ('the sample report', ws.report(ws.SAMPLE_REPORT)),
        ('a report with no events', report([])),
        ('a report with 2 events', report([change('new_object', ws.new_object(f'laptop_{laptop}')),
                                           change('object_missing', ws.missing(f'phone_{phone}'))])),
        ('a report with 3 events', report([change('person_count_changed', ws.people_changed(before, after)),
                                           change('object_returned', ws.returned(f'chair_{chair}')),
                                           change('new_object', ws.new_object(f'mac mini_{mini}'))])),
    ]


def run_program(script: bytes, report: dict) -> dict:
    """Run the learner's report_summary.py in a fresh sandbox with this report as the latest."""
    cfg = config()
    with tempfile.TemporaryDirectory(dir=cfg.root) as folder:
        home = Path(folder) / 'home'
        labs = home / cfg.relative / 'labs'
        latest = home / cfg.relative / 'Masks' / 'latest'
        labs.mkdir(parents=True)
        latest.mkdir(parents=True)
        (labs / 'report_summary.py').write_bytes(script)
        (latest / 'changes.json').write_text(json.dumps(report, indent=2) + '\n')
        out_path, err_path = Path(folder) / 'out', Path(folder) / 'err'
        unit = unit_name('check')
        command = limited(unit, PROGRAM_LIMITS, [f'--cpu={PROGRAM_SECONDS}']) + \
            bwrap(cfg, home, chdir=f'{cfg.project}/labs') + ['/usr/bin/python3', 'report_summary.py']
        timed_out = False
        with out_path.open('wb') as out, err_path.open('wb') as err:
            process = launch(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
            try:
                code = process.wait(timeout=PROGRAM_SECONDS + 4)
            except subprocess.TimeoutExpired:
                timed_out, code = True, None
                process.kill()
                process.wait()
                stop_unit(unit)
        read = lambda path: path.read_bytes()[:65536].decode('utf-8', errors='replace')  # noqa: E731
        return {'code': code, 'out': read(out_path), 'err': read(err_path),
                'timed_out': timed_out or code in {-9, 137, 152, -24}}


def output_lines(text: str) -> list[str]:
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').split('\n')]
    while lines and not lines[-1]:
        lines.pop()
    return lines


def quote(text: str, size: int = 90) -> str:
    text = text if len(text) <= size else text[:size - 1] + '…'
    return f'“{text}”'


def python_error(err: str) -> str:
    lines = [line for line in err.strip().splitlines() if line.strip()]
    if not lines:
        return ''
    where = next((m.group(1) for line in reversed(lines) for m in [re.search(r'line (\d+)', line)] if m), None)
    return lines[-1].strip() + (f' (line {where})' if where else '')


def grade_program(mode: str, script: bytes, rng: random.Random | None = None) -> tuple[bool, str]:
    rng = rng or random.Random(secrets.randbits(64))
    for description, report in hidden_reports(rng):
        result = run_program(script, report)
        changes = report['changes']
        expected = [f'{len(changes)} events'] + ([c['message'] for c in changes] if mode == 'messages' else [])
        got = output_lines(result['out'])
        if result['timed_out']:
            return False, f'With {description}, your program was still running after {PROGRAM_SECONDS} seconds. Look for a loop that never ends.'
        if result['code'] != 0:
            error = python_error(result['err']) or f'exit status {result["code"]}'
            if 'SyntaxError' in error or 'IndentationError' in error:
                return False, f'Python can’t run the file yet: {error}. Fix that line in nano, save, and try again.'
            return False, f'With {description}, your program stopped with an error: {error}.'
        if not got or got[0] != expected[0]:
            return False, (f'With {description}, the first line should be {quote(expected[0])}, but your program printed '
                           f'{quote(got[0]) if got else "nothing"}. Count the events from the report, don’t type the number in.')
        if mode == 'fix':
            continue
        if any('DEBUG' in line for line in got):
            return False, 'Remove the DEBUG line from the program: in nano, put the cursor on it and press Ctrl+K.'
        for index, line in enumerate(expected[1:], 1):
            if index >= len(got):
                return False, (f'With {description}, line {index + 1} should be {quote(line)}, but your program stopped '
                               f'after {len(got)} line{"s" if len(got) != 1 else ""}. Print every event’s message.')
            if got[index] != line:
                return False, (f'With {description}, line {index + 1} should be {quote(line)}, but it was {quote(got[index])}. '
                               'Print each event’s "message" value, one per line.')
        if len(got) > len(expected):
            return False, f'With {description}, your program printed extra lines after the messages, starting with {quote(got[len(expected)])}.'
    return True, ''


# ----------------------------------------------------------------- answers

VALUE_NAMES = frozenset({'monitor_path', 'report_reads', 'latest_function', 'backend_path', 'returned', 'new_count',
                         'previous', 'report_count', 'unreported', 'project_variable', 'watcher_pid'})


def normalize(value: str) -> str:
    value = (value or '').strip().strip('`"\'“”‘’').strip()
    value = re.sub(r'\s+', ' ', value)
    return value.rstrip('/') if len(value) > 1 else value


def expected_values(name: str, session: Session | None) -> tuple[set[str], bool]:
    """Accepted answers for a typed field, and whether case is ignored."""
    cfg = config()
    path = 'src/jarvis/vision/object_monitor.py'
    values = {
        'monitor_path': ({path, './' + path, f'{cfg.project}/{path}', '~/' + cfg.relative + '/' + path}, False),
        'report_reads': ({str(n) for n in ws.change_report_reads()}, False),
        'latest_function': ({ws.latest_function().lower(), ws.latest_function().lower() + '()'}, True),
        'backend_path': ({f'{cfg.project}/Jarvis-Web/backend'}, False),
        'returned': ({ws.RETURNED_OBJECT}, True),
        'new_count': ({str(ws.NEW_OBJECT_COUNT)}, False),
        'previous': ({ws.PREVIOUS_CAPTURE}, False),
        'report_count': ({str(ws.REPORT_COUNT)}, False),
        'unreported': ({ws.UNREPORTED_RUN, f'Masks/runs/{ws.UNREPORTED_RUN}'}, False),
        'project_variable': ({'jarvis_home', '$jarvis_home'}, True),
    }
    if name == 'watcher_pid':
        return (watcher_pids(session) if session else set()), False
    return values[name]


def lab_path(relative: str) -> str:
    cfg = config()
    return cfg.project + ('/' + relative if relative else '')


def check(task: dict, key: str, answers: dict | None) -> tuple[bool, str, list[dict]]:
    """Grade one Linux Lab activity. Returns (passed, message, field results)."""
    rules = task.get('check', {})
    needs_shell = any(name in rules for name in ('cwd', 'idle', 'program', 'music')) or \
        any(v == 'watcher_pid' for v in rules.get('values', {}).values())
    session = live(key)
    if needs_shell:
        ok, reason = availability()
        if not ok:
            return False, f'The Linux Lab isn’t available on this server, so this step can’t be checked here. {reason}', []
    if 'cwd' in rules or 'idle' in rules:
        if not session:
            return False, 'Start the terminal first, then try again.', []
        program, cwd = foreground(session)
        if program != 'bash':
            what = {'less': 'less (press q to quit it)', 'nano': 'nano (press Ctrl+X to leave it)'}.get(program, program or 'a program')
            return False, f'Your terminal is still running {what}. Get back to the $ prompt first.', []
        if 'cwd' in rules and cwd != lab_path(rules['cwd']):
            return False, (f'Your terminal is in {shown_folder(session, cwd)}. '
                           f'{task["check"].get("where", "That isn’t the folder this asks for.")} Run pwd to check.'), []
    if 'program' in rules:
        script = safe_read(ensure_workspace(key), f'{config().relative}/{ws.SCRIPT}', 65536)
        if script is None:
            return False, f'There is no {lab_path(ws.SCRIPT)}. Use Reset workspace if you deleted it.', []
        passed, message = grade_program(rules['program'], script)
        if not passed:
            return False, message, []
    if 'music' in rules:
        log = music_state(ensure_workspace(key))['log']
        played = next((i for i, e in enumerate(log) if e['ok'] and e['command'].startswith('play ')
                       and rules['music'].lower() in e['command'].lower()), None)
        if played is None:
            return False, f'The training player has no record of playing {rules["music"]} yet.', []
        if not any(e['command'] == 'pause' for e in log[played + 1:]):
            return False, f'{rules["music"]} is playing. Now pause it with the same program.', []
    results, passed = [], True
    for field in task.get('fields', []):
        given = str((answers or {}).get(field['id'], ''))[:300]
        notes = task.get('feedback', {}).get(field['id'], {})
        if 'options' in field:
            if given not in {o['id'] for o in field['options']}:
                results.append({'field': field['id'], 'status': 'missing', 'message': 'Choose an answer.'})
                passed = False
            elif given == task['answers'][field['id']]:
                results.append({'field': field['id'], 'status': 'correct', 'message': 'Correct.'})
            else:
                note = notes.get(given) or notes.get('default', 'Not this one. Look again.')
                results.append({'field': field['id'], 'status': 'try_again', 'message': note})
                passed = False
            continue
        value = normalize(given)
        if not value:
            results.append({'field': field['id'], 'status': 'missing', 'message': 'Type an answer.'})
            passed = False
            continue
        accepted, fold = expected_values(rules['values'][field['id']], session)
        if (value.lower() if fold else value) in accepted:
            results.append({'field': field['id'], 'status': 'correct', 'message': 'Correct.'})
        else:
            if rules['values'][field['id']] == 'watcher_pid' and not accepted:
                note = 'The training watcher isn’t running. Type exit, then press Enter to start a new shell; it starts again.'
            else:
                known = value.removeprefix('./').removeprefix(config().project + '/')
                note = notes.get(known) or notes.get('wrong', 'Not this one. Look again.')
            results.append({'field': field['id'], 'status': 'try_again', 'message': note})
            passed = False
    if not passed:
        wrong = [r for r in results if r['status'] != 'correct']
        return False, wrong[0]['message'] if len(wrong) == 1 else 'Not yet. Check the answers marked below.', results
    return True, 'Correct.' if results else 'That’s it.', results


def render(text: str) -> str:
    cfg = config()
    return text.replace('{project}', cfg.project).replace('{home}', cfg.home)


# --------------------------------------------------------------------- API

router = APIRouter(prefix='/api/onboarding/lab')


def training(request: Request) -> str:
    key = getattr(request.state, 'training', None)
    if not key:
        raise HTTPException(403, 'Open /onboarding to start training in this browser.')
    return key


def status_of(key: str) -> dict:
    ok, reason = availability()
    session = live(key)
    return {'available': ok, 'reason': reason, 'running': bool(session), 'session': session.id if session else None,
            'project': config().project, 'home': config().home}


@router.get('/status')
def lab_status(request: Request):
    return JSONResponse(status_of(training(request)), headers=NO_STORE)


class Size(BaseModel):
    cols: int = Field(100, ge=20, le=400)
    rows: int = Field(28, ge=5, le=200)


@router.post('/start')
def lab_start(body: Size, request: Request):
    key = training(request)
    start(key, body.cols, body.rows)
    return JSONResponse(status_of(key), headers=NO_STORE)


class Keys(BaseModel):
    session: str = Field(max_length=32)
    data: str = Field(max_length=8192)


def session_for(key: str, session_id: str) -> Session:
    session = live(key)
    if not session or session.id != session_id:
        known = SESSIONS.get(key)
        LOG.info('Linux Lab request for shell %s refused: current shell %s (%s)', session_id[:32],
                 known.id if known else None, 'running' if known and known.alive else 'closed')
        raise HTTPException(409, 'This terminal has closed. Press Enter to start a new shell.')
    return session


@router.post('/input')
def lab_input(body: Keys, request: Request):
    session = session_for(training(request), body.session)
    if not session.write(body.data.encode('utf-8', errors='replace')):
        raise HTTPException(409, 'The terminal isn’t accepting input right now.')
    return JSONResponse({'ok': True}, headers=NO_STORE)


class Resize(Size):
    session: str = Field(max_length=32)


@router.post('/resize')
def lab_resize(body: Resize, request: Request):
    session = session_for(training(request), body.session)
    try:
        session.use_fd(lambda fd: set_size(fd, body.cols, body.rows))
    except OSError:
        pass
    return JSONResponse({'ok': True}, headers=NO_STORE)


@router.get('/stream')
async def lab_stream(request: Request, session: str = '', offset: int = 0):
    key = training(request)
    current = SESSIONS.get(key)
    if not current or current.id != session[:32]:
        raise HTTPException(409, 'This terminal has closed. Press Enter to start a new shell.')
    begin = current.start_offset(max(0, offset))

    async def chunks():
        sent, deadline = begin, time.monotonic() + STREAM_SECONDS
        with current.lock:
            current.readers += 1
        try:
            while time.monotonic() < deadline:
                data, end, alive = current.read_from(sent)
                if data:
                    sent = end
                    yield data
                    continue
                if not alive or await request.is_disconnected():
                    return
                await asyncio.sleep(0.03)
        finally:
            with current.lock:
                current.readers -= 1
                if not current.readers:
                    current.unwatched_since = time.monotonic()

    return StreamingResponse(chunks(), media_type='application/octet-stream',
                             headers={**NO_STORE, 'X-Lab-Offset': str(begin), 'X-Accel-Buffering': 'no'})


@router.post('/reset')
def lab_reset(request: Request):
    key = training(request)
    ok, reason = availability()
    if not ok:
        raise HTTPException(503, reason)
    stop(key, 'Workspace reset.')
    remove_workspace(key)
    ensure_workspace(key)
    return JSONResponse(status_of(key), headers=NO_STORE)


@router.get('/music')
def lab_music(request: Request):
    key = training(request)
    home = workspace(key)
    state = music_state(home) if home.is_dir() else {'state': 'stopped', 'track': None, 'log': []}
    state['log'] = state['log'][-6:]
    return JSONResponse(state, headers=NO_STORE)
