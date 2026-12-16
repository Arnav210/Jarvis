"""Local speaker policy and per-conversation reply context."""
from contextlib import contextmanager
from pathlib import Path
import os
import re

ALLOWED = {name.lower():name for name in ("Arnav", "Shriya", "Soni", "Xavier")}
THRESHOLD = float(os.getenv("JARVIS_SPEAKER_THRESHOLD", "0.55"))
MIN_MARGIN = float(os.getenv("JARVIS_SPEAKER_MIN_MARGIN", "0.20"))


def accepted(name, score, gap):
    try:
        if THRESHOLD <= float(score) <= 1 and MIN_MARGIN <= float(gap) <= 2:
            return ALLOWED.get(name.casefold(),"Unknown")
    except (ValueError, TypeError, AttributeError):
        pass
    return "Unknown"


def current():
    return accepted(os.getenv("JARVIS_SPEAKER"),os.getenv("JARVIS_SPEAKER_SCORE"),
                    os.getenv("JARVIS_SPEAKER_MARGIN"))


def folder():
    value = os.getenv("JARVIS_VOICE_CONTEXT")
    return Path(value) if value else None


@contextmanager
def turn():
    # One temporary parent per wake session. Keep playback control files shared.
    root = os.getenv("JARVIS_INTERRUPT_DIR") or os.getenv("JARVIS_MANUAL_CONTEXT")
    if not root or not Path(root).is_dir():
        yield
        return
    base = Path(root)/"voices"
    name = current()
    marker = base/"active"
    key = name.lower()
    target = base/key
    target.mkdir(mode=0o700,parents=True,exist_ok=True)
    if key == "unknown" and marker.exists() and marker.read_text() != key:
        for item in ("history.json","last.txt","vision.json"):
            (target/item).unlink(missing_ok=True)
    marker.write_text(key)
    updates = {"JARVIS_VOICE_CONTEXT":str(target),
               "JARVIS_HISTORY_FILE":str(target/"history.json"),
               "JARVIS_SPEAKER":name}
    before = {k:os.getenv(k) for k in updates}
    os.environ.update(updates)
    try:
        yield
    finally:
        for k,value in before.items():
            if value is None:
                os.environ.pop(k,None)
            else:
                os.environ[k] = value


def corrected():
    path = folder()
    if path:
        (path/"no-name").touch()


def mark_addressed():
    path = folder()
    if path:
        (path/"addressed").touch()


def name():
    path = folder()
    if path and (path/"no-name").exists():
        return None
    speaker = current()
    return speaker if speaker != "Unknown" else None


def address(message):
    """Use a name once on an eligible response, never on an error or a quote."""
    who = name()
    if not who:
        return message
    path = folder()
    used = path/"addressed" if path else None
    if re.search(r"\b"+re.escape(who)+r"\b",message,re.I):
        if used:
            used.touch()
        return message
    if used and used.exists():
        return message
    if message in ("I'm doing well. How about you?", "Pretty good. How about you?",
                   "Going well. How's yours?", "Doing well. How's yours?"):
        mark_addressed()
        return message[:-1] + f", {who}?"
    if not re.fullmatch(r"(?:Hello|I'm doing well|Good morning|Good afternoon|Good evening|Goodbye|"
                        r"You're welcome|Welcome home|Happy Halloween|"
                        r"It's [^.!?]{1,70}|I counted [^.!?]{1,55}|"
                        r"You rolled a \d+|I spotted [^.!?]{1,55})[.!]", message):
        return message
    if used:
        used.touch()
    return f"{message[:-1]}, {who}{message[-1]}"

