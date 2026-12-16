"""Play a single continuous PCM stream, with optional interruption detection."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading


def playback_started():
    if os.getenv("JARVIS_STATUS_FILE"):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from jarvis.ui.jarvis_status import emit
        emit("speaking", "Playing the response through the room speaker.")


def opening_phrase(reply):
    # Give Piper a short initial clause while leaving the displayed text intact.
    import re
    words = list(re.finditer(r"\S+", reply))
    if len(words) >= 12:
        for i in range(5, min(11, len(words) - 3)):
            if any(w.group().endswith((".", "!", "?", ",", ";", ":")) for w in words[:i]):
                break
            if words[i].group().lower() in {"and", "but", "because", "while", "so", "which", "before", "after"}:
                return reply[:words[i-1].end()] + "\n" + reply[words[i].start():]
    return reply


def packets(stream):
    while True:
        size = stream.read(4)
        if len(size) != 4:
            raise EOFError("missing Piper completion marker")
        n = int.from_bytes(size, "little")
        if not n:
            return
        if n > 32_000_000 or n % 2:
            raise ValueError("invalid PCM length")
        pcm = stream.read(n)
        if len(pcm) != n:
            raise EOFError("incomplete Piper audio")
        yield pcm


class Reference:
    """A growing copy of the audio at the microphone sample rate."""
    def __init__(self, rate, module):
        self.rate = rate
        self.module = module
        self.data = module.np.empty(0)

    def add(self, pcm):
        np = self.module.np
        samples = np.frombuffer(pcm, dtype="<i2")
        points = np.arange(0, len(samples), self.rate / self.module.RATE)
        self.data = np.concatenate((self.data, np.interp(points, np.arange(len(samples)), samples)))

    def __getitem__(self, key):
        return self.data[key]


def play(stream, reply, delay):
    rate = int(stream.readline(24))
    if not 8000 <= rate <= 96000:
        raise ValueError("invalid sample rate")
    parts = packets(stream)
    folder = Path(os.environ["JARVIS_INTERRUPT_DIR"]) if os.getenv("JARVIS_INTERRUPT_DIR") else None
    interrupt = None
    if folder and folder.is_dir():
        import jarvis_interrupt as interrupt
    lead = bytes(2 * int(rate * float(delay) / 1000))
    first = lead + next(parts)
    latency = os.getenv("JARVIS_PLAYBACK_LATENCY", "200ms")
    ref = None
    if interrupt:
        if (folder / "action").exists():
            return 0
        (folder / "playing").touch()
        latency = os.getenv("JARVIS_INTERRUPT_LATENCY", "60ms")
        ref = Reference(rate, interrupt)
    player = subprocess.Popen(["pw-play", "--latency", latency, "--rate", str(rate),
                               "--channels", "1", "--format", "s16", "-"],
                              stdin=subprocess.PIPE)
    mic = None
    errors = []

    def feed():
        try:
            with player.stdin as pipe:
                import itertools
                for index, pcm in enumerate(itertools.chain((first,), parts)):
                    if ref is not None:
                        ref.add(pcm)
                    if index == 0:
                        # Submit a small block before notifying the console. A full
                        # sentence can block on PipeWire for several seconds.
                        start = len(lead) + 2048
                        pipe.write(pcm[:start])
                        pipe.flush()
                        try:
                            playback_started()
                        except Exception as exc:
                            print("Playback status:", type(exc).__name__, file=sys.stderr)
                        pcm = pcm[start:]
                    pipe.write(pcm)
                    pipe.flush()
        except Exception as exc:
            errors.append(type(exc).__name__)

    try:
        writer = threading.Thread(target=feed, daemon=True)
        writer.start()
        if interrupt:
            try:
                mic = interrupt.open_mic()
            except OSError:
                pass
            if mic:
                try:
                    if interrupt.monitor(player, interrupt.frames(mic, player), ref, reply, folder):
                        return 0
                finally:
                    if not (folder / "action").exists():
                        player.send_signal(signal.SIGCONT)
        result = player.wait()
        writer.join(timeout=1)
        if errors or writer.is_alive():
            print("Incomplete Piper stream", file=sys.stderr)
            return 1
        return result
    except Exception as exc:
        # Do not replay words already heard if a stream fails mid-answer.
        print("Playback failed", type(exc).__name__, file=sys.stderr)
        return 1
    finally:
        if interrupt:
            interrupt.finish(mic)
            interrupt.finish(player)
        elif player.poll() is None:
            player.kill()
            player.wait()


def main(address, delay, length, silence, volume, reply):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    request = {"stream": [opening_phrase(reply), length, silence, volume]}
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(1)
            sock.connect(address)
            sock.sendall(json.dumps(request).encode() + b"\n")
            sock.settimeout(40)
            with sock.makefile("rb") as stream:
                return play(stream, reply, delay)
    except (OSError, ValueError, StopIteration, EOFError, ImportError):
        return 75  # No playback started. The shell can use its WAV fallback.


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))

