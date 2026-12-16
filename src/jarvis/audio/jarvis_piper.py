"""Resident Jarvis voice. Only the server imports Piper."""
import io
import json
import socket
import sys
import time
import wave
from pathlib import Path


def chunks(voice, text, length, silence, volume, split=False):
    import re
    from piper.config import SynthesisConfig
    settings = SynthesisConfig(length_scale=float(length), volume=float(volume))
    rate = voice.config.sample_rate
    gap = bytes(2 * int(rate * float(silence)))
    for line in text.splitlines():
        # Keep numbers, names and short sentences together. Let Piper detect
        # sentence boundaries and break longer clauses only at punctuation.
        phrases = [line]
        if split and len(line.split()) >= 12:
            phrases = re.split(r"(?<=[,;:])\s+(?=[A-Za-z])|\s+—\s+", line)
        pending = ""
        for index, part in enumerate(phrases):
            pending += (" " if pending else "") + part
            if len(pending.split()) >= 5 or index == len(phrases) - 1:
                for i, chunk in enumerate(voice.synthesize(pending.strip(), settings)):
                    yield (gap if i else b"") + chunk.audio_int16_bytes
                pending = ""


def render(voice, *args):
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, voice.config.sample_rate, 0, "NONE", "NONE"))
        for pcm in chunks(voice, *args):
            wav.writeframesraw(pcm)
        if not wav.getnframes():
            raise ValueError("empty audio")
    return data.getvalue()



def serve(address, model):
    import socketserver
    from piper import PiperVoice
    voice = PiperVoice.load(model)
    render(voice, "Ready.", 1.05, 0.2, 1)

    class Handler(socketserver.StreamRequestHandler):
        timeout = 5

        def handle(self):
            try:
                request = json.loads(self.rfile.readline(262144))
                start = time.monotonic()
                if isinstance(request, dict):
                    self.connection.settimeout(60)
                    self.wfile.write(f"{voice.config.sample_rate}\n".encode())
                    for index, pcm in enumerate(chunks(voice, *request["stream"], split=True)):
                        self.wfile.write(len(pcm).to_bytes(4, "little") + pcm)
                        if index == 0:
                            print(f"first_ms={1000*(time.monotonic()-start):.0f}", flush=True)
                    self.wfile.write(bytes(4))
                else:
                    self.wfile.write(render(voice, *request))
                print(f"synthesis_ms={1000*(time.monotonic()-start):.0f}", flush=True)
            except (BrokenPipeError, ConnectionResetError):
                return  # interrupted reply
            except Exception as exc:
                print("request failed:", type(exc).__name__, flush=True)

    Path(address).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(address, Handler) as server:
        print("Voice ready", flush=True)
        server.serve_forever()


def client(address, *settings):
    request = json.dumps([sys.stdin.read(), *settings]).encode()
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(1)
        sock.connect(address)
        sock.sendall(request + b"\n")
        sock.shutdown(socket.SHUT_WR)
        sock.settimeout(40)
        with sock.makefile("rb") as stream:
            audio = stream.read()
    if len(audio) <= 44 or int.from_bytes(audio[4:8], "little") + 8 != len(audio):
        raise ValueError("incomplete audio")
    sys.stdout.buffer.write(audio)


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        serve(*sys.argv[2:])
    else:
        try:
            client(*sys.argv[2:])
        except (OSError, ValueError):
            sys.exit(1)

