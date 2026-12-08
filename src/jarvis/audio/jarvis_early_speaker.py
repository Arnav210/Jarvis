"""Identify a command speaker and keep their ReSpeaker color active for the turn."""
from pathlib import Path
import os
import subprocess
import tempfile
import wave

from jarvis.audio.jarvis_respeaker_led import SPEAKER_COLORS


class CommandSpeaker:
    def __init__(self, project):
        self.python = project / ".venv-speaker/bin/python"
        audio_dir = project / "src/jarvis/audio"
        self.recognizer = audio_dir / "jarvis_speaker.py"
        self.led_tool = audio_dir / "jarvis_respeaker_led.py"
        self.preview = None
        self.worker = None
        self.light = None
        self.result = ""

    def start(self, audio_path):
        try:
            self.worker = subprocess.Popen(
                [self.python, self.recognizer, "identify", "--response-color", audio_path],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            )
        except OSError:
            pass

    def start_preview(self, frames):
        try:
            with tempfile.NamedTemporaryFile(
                dir=os.environ.get("XDG_RUNTIME_DIR"), prefix="jarvis-voice-preview-",
                suffix=".wav", delete=False,
            ) as preview:
                self.preview = Path(preview.name)
                with wave.open(preview, "wb") as audio:
                    audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                    audio.writeframes(b"".join(frames))
            self.start(self.preview)
        except OSError:
            pass

    def poll(self):
        if self.worker is None or self.worker.poll() is None:
            return
        output, _ = self.worker.communicate()
        self.worker = None
        result = output.strip()
        fields = result.split("|")
        if len(fields) != 4 or not fields[0] or fields[0] == "Unknown":
            return
        self.result = result
        speaker = fields[3]
        if speaker not in SPEAKER_COLORS:
            return
        try:
            # An open pipe keeps the LED helper running through capture and reply.
            # Closing it ends the helper's playback command and restores the LEDs.
            self.light = subprocess.Popen(
                [self.python, self.led_tool, speaker, "/bin/cat"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass

    def finish_prediction(self, audio_path):
        self.poll()
        if not self.result and self.worker is None:
            self.start(audio_path)
        if self.worker is not None:
            try:
                self.worker.wait(timeout=0.75)
            except subprocess.TimeoutExpired:
                self.stop_worker()
            self.poll()
        return self.result

    def light_is_active(self):
        return self.light is not None and self.light.poll() is None

    def stop_worker(self):
        if self.worker is not None:
            self.worker.kill()
            self.worker.communicate()
            self.worker = None

    def close(self):
        self.stop_worker()
        if self.preview is not None:
            self.preview.unlink(missing_ok=True)
        if self.light is not None:
            self.light.stdin.close()
            try:
                self.light.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.light.terminate()
                try:
                    self.light.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.light.kill()
                    self.light.wait()
