"""Local, in-memory voice identification for previews and full commands."""
import os
from pathlib import Path
import socket

LIMIT = 2 * 1024 * 1024
UNKNOWN = "Unknown|0.000|0.000|"


def address():
    runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return os.getenv("JARVIS_VOICE_ID_SOCKET", runtime + "/jarvis-voice-id/match.sock")


def lookup(path):
    # No dependency imports on the fast client path.
    if any(k in os.environ for k in ("JARVIS_SPEAKER_MODEL", "JARVIS_SPEAKER_THRESHOLD",
                                     "JARVIS_SPEAKER_MIN_MARGIN")):
        return None
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(0.8)
            client.connect(address())
            with open(path, "rb") as source:
                audio = source.read(LIMIT + 1)
            if len(audio) > LIMIT:
                return None
            client.sendall(audio)
            client.shutdown(socket.SHUT_WR)
            with client.makefile("rb") as f:
                reply = f.readline(256).decode().strip()
            if reply.count("|") == 3:
                return reply
    except (OSError, UnicodeError):
        pass
    return None


def serve():
    import io
    import socketserver
    import wave
    from jarvis.audio import jarvis_speaker as speaker
    model = speaker.extractor()

    class Handler(socketserver.StreamRequestHandler):
        timeout = 1

        def handle(self):
            try:
                data = self.rfile.read(LIMIT + 1)
                if not data or len(data) > LIMIT:
                    return
                try:
                    result = speaker.recognize(io.BytesIO(data), model, speaker.load_profiles())
                except (ValueError, EOFError, wave.Error):
                    result = UNKNOWN
                self.wfile.write(result.encode() + b"\n")
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass  # early preview may have been cancelled
            except Exception as error:
                print("Voice lookup failed:", type(error).__name__, flush=True)

    path = address()
    Path(path).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(path, Handler) as server:
        print("Voice model ready", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    serve()

