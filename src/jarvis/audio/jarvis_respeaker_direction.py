"""Track the ReSpeaker's selected microphone beam during command capture."""

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

from contextlib import closing, redirect_stdout
import math
import os
import signal
import subprocess
import time

from jarvis.audio.jarvis_respeaker_led import LED_ERRORS, open_respeaker


POLL_SECONDS = .12
VOICE_HOLD_SECONDS = .20
MIN_MOVE_DEGREES = 5


class VoiceDirection:
    def __init__(self, project, *, wake_detected=False):
        self.python = project / ".venv-speaker/bin/python"
        self.worker = None
        self.buffer = b""
        self.angle = None
        self.last_voice = time.monotonic() if wake_detected else -math.inf

    def __enter__(self):
        try:
            self.worker = subprocess.Popen(
                [self.python, __file__], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
            os.set_blocking(self.worker.stdout.fileno(), False)
        except OSError:
            self.__exit__(None, None, None)
            self.worker = None
        return self

    def update(self, voiced):
        now = time.monotonic()
        if voiced:
            self.last_voice = now
        if self.worker is None:
            return None
        try:
            chunk = os.read(self.worker.stdout.fileno(), 4096)
        except OSError:
            return None
        if not chunk:
            return None
        lines = (self.buffer + chunk).split(b"\n")
        self.buffer = lines.pop()
        if not lines or now - self.last_voice > VOICE_HOLD_SECONDS:
            return None
        try:
            angle = int(lines[-1])
        except ValueError:
            return None
        if not 0 <= angle < 360:
            return None
        if self.angle is not None and abs((angle - self.angle + 180) % 360 - 180) < MIN_MOVE_DEGREES:
            return None
        self.angle = angle
        return angle

    def __exit__(self, *_):
        if self.worker is None:
            return
        self.worker.terminate()
        try:
            self.worker.wait(timeout=.5)
        except subprocess.TimeoutExpired:
            self.worker.kill()
            self.worker.wait()
        finally:
            self.worker.stdout.close()


def stream_directions():
    # Firmware 2.0.7 ties DOA_VALUE to its LED effect. The DSP beam is
    # independent, so the eye can track while the speaker ring is rotating.
    with open(os.devnull, "w") as noise:
        with redirect_stdout(noise):
            device = open_respeaker()
        with closing(device):
            device.TIMEOUT = 150
            while True:
                try:
                    with redirect_stdout(noise):
                        bearing = device.read("AEC_AZIMUTH_VALUES")[-1]
                    if 0 <= bearing <= math.tau + .01:
                        print(round(math.degrees(bearing)) % 360, flush=True)
                except (OSError, ValueError):
                    pass
                time.sleep(POLL_SECONDS)


def stop_on_term(_signum, _frame):
    raise SystemExit


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop_on_term)
    try:
        stream_directions()
    except LED_ERRORS:
        pass
