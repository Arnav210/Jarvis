#!/usr/bin/env python3
"""Continuously detect 'Hey Jarvis', then run a conversation session."""

from __future__ import annotations

# Allow the dedicated runtime interpreters to execute this source file directly.
if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))


import os
import re
import select
from jarvis.audio.jarvis_listen_control import listening_paused, begin_capture, finish_requested, end_capture
from jarvis.computer.jarvis_reset import generation
import signal
import subprocess
import sys
import tempfile
import time
import wave
from collections import deque
from contextlib import closing
from itertools import count
from pathlib import Path
from jarvis.ui.jarvis_status import emit as status_emit, runtime as status_runtime, open_window as open_status_window, attention as status_attention

from jarvis.audio.jarvis_mic_meter import MicMeter
from jarvis.audio.jarvis_early_speaker import CommandSpeaker
from jarvis.audio.jarvis_respeaker_direction import VoiceDirection
from jarvis.audio.jarvis_manual_listen import manual_active

import numpy as np
import openwakeword
from openwakeword.model import Model


PROJECT = Path.home() / "Jarvis"
LISTEN_COMMAND = Path.home() / ".local" / "bin" / "jarvis-listen"
SIMPLE_VOICE = os.getenv("JARVIS_SIMPLE_VOICE") == "1"
BARGE_IN_COMMAND = PROJECT / "src/jarvis/audio/jarvis_bargein.py"
CANCEL_EXIT_STATUS = 10
MIC_DEVICE = os.environ.get("JARVIS_MIC_DEVICE", "pipewire")
THRESHOLD = float(os.environ.get("JARVIS_WAKE_THRESHOLD", "0.5"))
FRAME_SAMPLES = 1280  # 80 ms of 16 kHz, signed 16-bit mono audio
FRAME_BYTES = FRAME_SAMPLES * 2
EARLY_VOICE_FRAMES = 12  # 0.96 seconds above the capture speech threshold
COOLDOWN_SECONDS = float(os.environ.get("JARVIS_WAKE_COOLDOWN", "1.5"))
COMMAND_PRE_ROLL_SECONDS = float(os.environ.get("JARVIS_COMMAND_PRE_ROLL", "1.2"))
COMMAND_MAX_SECONDS = float(os.environ.get("JARVIS_COMMAND_MAX_SECONDS", "8"))
COMMAND_MIN_SECONDS = float(os.environ.get("JARVIS_COMMAND_MIN_SECONDS", "0.6"))
COMMAND_START_TIMEOUT = float(os.environ.get("JARVIS_COMMAND_START_TIMEOUT", "2"))
COMMAND_SILENCE_SECONDS = float(os.environ.get("JARVIS_COMMAND_SILENCE_SECONDS", "0.8"))
COMMAND_RMS_THRESHOLD = float(os.environ.get("JARVIS_COMMAND_RMS_THRESHOLD", "450"))
FOLLOW_UP_WAIT_SECONDS = float(os.environ.get("JARVIS_FOLLOW_UP_WAIT_SECONDS", "5"))
# Zero keeps the session open while the user keeps replying.
CONVERSATION_MAX_TURNS = int(os.environ.get("JARVIS_CONVERSATION_MAX_TURNS", "4"))
if CONVERSATION_MAX_TURNS < 0:
    CONVERSATION_MAX_TURNS = 1
END_SESSION_PATTERN = re.compile(
    r"\b(?:that's all|that is all|goodbye|bye jarvis|end (?:the )?conversation|"
    r"stop listening|no thanks|nothing else|never mind|stop responding|pause jarvis|jarvis pause|go to sleep jarvis)\b"
)

running = True
recorder: subprocess.Popen[bytes] | None = None


def log(message: str) -> None:
    print(message, flush=True)


def stop_recorder() -> None:
    global recorder
    if recorder is None:
        return
    if recorder.poll() is None:
        recorder.terminate()
        try:
            recorder.wait(timeout=2)
        except subprocess.TimeoutExpired:
            recorder.kill()
            recorder.wait(timeout=2)
    recorder = None


def stop_service(_signum: int, _frame: object) -> None:
    global running
    running = False
    stop_recorder()


def start_recorder() -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [
            "arecord",
            "-q",
            "--device",
            MIC_DEVICE,
            "--format",
            "S16_LE",
            "--rate",
            "16000",
            "--channels",
            "1",
            "--file-type",
            "raw",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )


def read_frame(stream: object, deadline: float | None = None, reset_token: str | None = None, finish_token: str | None = None) -> bytes:
    data = bytearray()
    while running and len(data) < FRAME_BYTES:
        if listening_paused() or (reset_token is not None and generation() != reset_token):
            break
        if finish_token is not None and finish_requested(finish_token):
            break
        remaining = .1 if deadline is None else min(.1, deadline - time.monotonic())
        if remaining <= 0:
            break
        if not select.select([stream], [], [], remaining)[0]:
            continue
        chunk = os.read(stream.fileno(), FRAME_BYTES - len(data))
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


def capture_command(
    stream: object,
    pre_roll: tuple[bytes, ...],
    speaker: CommandSpeaker | None = None,
    *,
    direction_tracker: VoiceDirection | None = None,
    start_timeout: float = COMMAND_START_TIMEOUT,
    require_speech: bool = False,
    label: str = "one-shot command",
) -> Path | None:
    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"))
    file_descriptor, audio_name = tempfile.mkstemp(
        prefix="jarvis-command-",
        suffix=".wav",
        dir=runtime_dir,
    )
    os.close(file_descriptor)
    audio_path = Path(audio_name)

    frames = list(pre_roll)
    reset_token = generation()
    new_frame_count = 0
    speech_frame_count = 0
    voiced_frames = 0
    speech_seen = False
    silent_frame_count = 0
    # Give speech its own budget after onset, including late follow-ups.
    command_window = min(15.0, max(0.08, COMMAND_MAX_SECONDS))
    deadline = time.monotonic() + start_timeout
    command_max_frames = max(1, int(command_window * 16000 / FRAME_SAMPLES))
    max_frames = command_max_frames + int(start_timeout * 16000 / FRAME_SAMPLES)
    minimum_frames = max(1, int(COMMAND_MIN_SECONDS * 16000 / FRAME_SAMPLES))
    start_timeout_frames = max(1, int(start_timeout * 16000 / FRAME_SAMPLES))
    silence_frames_needed = max(1, int(np.ceil(COMMAND_SILENCE_SECONDS * 16000 / FRAME_SAMPLES)))
    pause_frames = silence_frames_needed

    meter = MicMeter(threshold=COMMAND_RMS_THRESHOLD)
    meter.start()
    capture_token = begin_capture()
    try:
        while running and new_frame_count < max_frames:
            raw = read_frame(stream, deadline=deadline, reset_token=reset_token, finish_token=capture_token)
            if len(raw) != FRAME_BYTES:
                break
            frames.append(raw)
            new_frame_count += 1

            frame = np.frombuffer(raw, dtype=np.int16)
            rms = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)))
            meter.feed(raw)
            voiced = rms >= COMMAND_RMS_THRESHOLD
            if voiced:
                if not speech_seen:
                    deadline = time.monotonic() + command_window
                elif silent_frame_count >= 5:
                    # After a hesitation of at least 400 ms, allow two more frames.
                    pause_frames = silence_frames_needed + 2
                if require_speech and not speech_seen:
                    # Keep 400 ms of onset, not the whole wait. A late reply gets
                    # the same command window and speaker preview as an early one.
                    frames = frames[-6:]
                    status_emit(
                        'listening', 'Follow-up speech detected.', result='running',
                        wake_direction='pending',
                    )
                speech_seen = True
                silent_frame_count = 0
                voiced_frames += 1
                if speaker is not None and voiced_frames == EARLY_VOICE_FRAMES:
                    speaker.start_preview(frames[len(pre_roll):])
            elif speech_seen:
                silent_frame_count += 1
            if speech_seen:
                speech_frame_count += 1
            if speaker is not None:
                speaker.poll()
            if direction_tracker is not None:
                angle = direction_tracker.update(voiced)
                if angle is not None:
                    status_emit(wake_direction=angle)

            if new_frame_count >= minimum_frames:
                if speech_seen and silent_frame_count >= pause_frames:
                    break
                if speech_seen and speech_frame_count >= command_max_frames:
                    break
                if not speech_seen and new_frame_count >= start_timeout_frames:
                    break

        if listening_paused() or generation() != reset_token:
            audio_path.unlink(missing_ok=True)
            log('Command recording paused from console')
            return None

        if require_speech and voiced_frames < 2:
            audio_path.unlink(missing_ok=True)
            log("No follow-up heard; conversation session ended")
            return None

        with wave.open(str(audio_path), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(b"".join(frames))
    except Exception:
        audio_path.unlink(missing_ok=True)
        raise
    finally:
        end_capture(capture_token)
        meter.stop()

    duration = len(frames) * FRAME_SAMPLES / 16000
    log(f"Captured {label} ({duration:.2f}s)")
    return audio_path


def load_model() -> Model:
    package_dir = Path(openwakeword.__file__).parent
    matches = list(package_dir.rglob("hey_jarvis_v0.1.onnx"))
    if not matches:
        raise FileNotFoundError("The Hey Jarvis wake-word model is missing")
    log(f"Loading wake-word model: {matches[0]}")
    return Model(wakeword_model_paths=[str(matches[0])])


def stop_process(process: subprocess.Popen[object] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)


def stop_process_group(process: subprocess.Popen[object]) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=3)


def normalize_transcript(text: str) -> str:
    text = re.sub(r"[^a-z0-9' ]+", " ", text.lower().replace("’", "'"))
    return re.sub(r"\s+", " ", text).strip()


def is_end_session_phrase(text: str) -> bool:
    normalized = normalize_transcript(text)
    return normalized in {"", "blank audio", "silence", "bye", "cancel", "jarvis stop"} or bool(
        END_SESSION_PATTERN.search(normalized)
    )


def capture_follow_up(speaker: CommandSpeaker, direction: VoiceDirection) -> Path | None:
    global recorder
    recorder = start_recorder()
    if recorder.stdout is None:
        log("Follow-up microphone stream could not be opened")
        stop_recorder()
        return None
    status_emit("listening", f"Listening for a follow-up for {FOLLOW_UP_WAIT_SECONDS:g}s.",
                result="running", wake_direction="pending", speaker="Pending")
    log(f"Waiting up to {FOLLOW_UP_WAIT_SECONDS:.1f}s for a follow-up")
    try:
        return capture_command(
            recorder.stdout,
            (),
            speaker,
            direction_tracker=direction,
            start_timeout=FOLLOW_UP_WAIT_SECONDS,
            require_speech=True,
            label="follow-up",
        )
    finally:
        stop_recorder()


def run_command_cycle(
    audio_path: Path, speaker: CommandSpeaker, wake_direction: int | str | None = None,
    interrupt_dir: Path | None = None,
) -> tuple[str, str]:
    stop_recorder()
    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"))
    descriptor, transcript_name = tempfile.mkstemp(
        prefix="jarvis-transcript-",
        suffix=".txt",
        dir=runtime_dir,
    )
    os.close(descriptor)
    transcript_path = Path(transcript_name)
    environment = os.environ.copy()
    if SIMPLE_VOICE:
        environment.pop("JARVIS_INTERRUPT_DIR", None)
    elif interrupt_dir is not None:
        environment["JARVIS_INTERRUPT_DIR"] = str(interrupt_dir)
        (interrupt_dir / "playing").unlink(missing_ok=True)
        if audio_path == interrupt_dir / "next.wav":
            # Transcription already happened while playback was paused.
            environment["JARVIS_INTERRUPT_TEXT"] = (interrupt_dir / "next.txt").read_text()
            (interrupt_dir / "next.txt").unlink()
            audio_path = audio_path.rename(interrupt_dir / "current.wav")
    environment["JARVIS_MIC_DEVICE"] = MIC_DEVICE
    environment["JARVIS_AUDIO_FILE"] = str(audio_path)
    environment["JARVIS_TRANSCRIPT_FILE"] = str(transcript_path)
    environment["JARVIS_WAKE_DIRECTION"] = "" if wake_direction is None else str(wake_direction)
    command: subprocess.Popen[object] | None = None
    barge_in: subprocess.Popen[object] | None = None
    outcome = "error"
    transcript = ""
    try:
        result = speaker.finish_prediction(audio_path)
        if result:
            environment["JARVIS_EARLY_SPEAKER_RESULT"] = result
            if speaker.light_is_active():
                environment["JARVIS_EARLY_LED_ACTIVE"] = "1"
        command = subprocess.Popen(
            [str(LISTEN_COMMAND)],
            env=environment,
            start_new_session=True,
        )
        if not SIMPLE_VOICE and BARGE_IN_COMMAND.is_file():
            barge_in = subprocess.Popen(
                [sys.executable, str(BARGE_IN_COMMAND)],
                env=environment,
            )

        deadline = time.monotonic() + 180
        while True:
            returncode = command.poll()
            if returncode is not None:
                log(f"Command cycle finished with status {returncode}")
                outcome = "completed" if returncode == 0 else "error"
                break

            if not running:
                stop_process_group(command)
                outcome = "stopped"
                log("Command cycle stopped with wake service")
                break

            if barge_in is not None and interrupt_dir and (interrupt_dir / "playing").exists():
                stop_process(barge_in)
                barge_in = None
            if barge_in is not None and barge_in.poll() is not None:
                if barge_in.returncode == CANCEL_EXIT_STATUS:
                    log("Barge-in cancellation detected")
                    stop_process_group(command)
                    outcome = "cancelled"
                    log("Command cycle cancelled")
                    break
                log(f"Barge-in monitor exited with status {barge_in.returncode}")
                barge_in = None

            if time.monotonic() >= deadline:
                status_attention("Command timed out. Say Hey Jarvis to try again.")
                stop_process_group(command)
                outcome = "timeout"
                log("Command cycle timed out")
                break
            time.sleep(0.1)
    except OSError as error:
        status_attention("Could not start the command listener.")
        log(f"Could not launch jarvis-listen: {error}")
    finally:
        stop_process(barge_in)
        audio_path.unlink(missing_ok=True)
        try:
            transcript = transcript_path.read_text(encoding="utf-8").strip()
        except OSError:
            transcript = ""
        transcript_path.unlink(missing_ok=True)

    return outcome, transcript


def run_conversation(model: Model, pre_roll: tuple[bytes, ...]) -> None:
    runtime = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
    with tempfile.TemporaryDirectory(prefix="jarvis-turn-", dir=runtime) as folder:
        conversation_turns(pre_roll, Path(folder))

    if hasattr(model, "reset"):
        model.reset()
    time.sleep(COOLDOWN_SECONDS)


def conversation_turns(pre_roll: tuple[bytes, ...], folder: Path) -> None:
    session = generation()
    for turn in ((1,) if SIMPLE_VOICE else count(1)):
        if not running or listening_paused() or generation() != session or manual_active():
            break
        with closing(CommandSpeaker(PROJECT)) as speaker:
            with VoiceDirection(PROJECT, wake_detected=turn == 1) as direction:
                if (folder / "next.wav").is_file():
                    audio_path = folder / "next.wav"
                elif turn == 1:
                    audio_path = capture_command(
                        recorder.stdout, pre_roll, speaker, direction_tracker=direction
                    )
                else:
                    audio_path = capture_follow_up(speaker, direction)
            if audio_path is None:
                break
            if not running or listening_paused() or generation() != session:
                audio_path.unlink(missing_ok=True)
                break
            angle = 'pending' if direction.angle is None else direction.angle
            outcome, transcript = run_command_cycle(audio_path, speaker, angle, folder)
        if not running or outcome != "completed":
            break
        action_file = folder / "action"
        if action_file.exists():
            action = action_file.read_text()
            action_file.unlink()
            log(f"Speech interruption: {action}")
            if action == "stop":
                break
            if action in {"redirect", "wait"} and not (CONVERSATION_MAX_TURNS and turn >= CONVERSATION_MAX_TURNS):
                continue
        if is_end_session_phrase(transcript):
            log("Conversation ended by spoken phrase")
            break
        if CONVERSATION_MAX_TURNS and turn >= CONVERSATION_MAX_TURNS:
            log(f"Conversation reached the {CONVERSATION_MAX_TURNS}-turn limit")
            break

    if running and not listening_paused() and generation() == session and not manual_active():
        status_emit("standby", "Conversation ended. Say Hey Jarvis to start again.", result="idle")

def main() -> int:
    global recorder
    signal.signal(signal.SIGTERM, stop_service)
    signal.signal(signal.SIGINT, stop_service)

    if not LISTEN_COMMAND.exists():
        log(f"Missing command: {LISTEN_COMMAND}")
        return 1

    model = load_model()
    try:
        os.environ['JARVIS_STATUS_FILE'] = str(status_runtime() / 'state.json')
        status_emit('standby', 'Wake listener ready. Say Hey Jarvis to start a conversation.', result='idle')
    except OSError:
        pass
    log(f"Wake listener ready on {MIC_DEVICE}; threshold={THRESHOLD:.2f}")
    pre_roll_frame_count = max(1, int(COMMAND_PRE_ROLL_SECONDS * 16000 / FRAME_SAMPLES))

    while running:
        if listening_paused():
            time.sleep(.1)
            continue
        recent_audio: deque[bytes] = deque(maxlen=pre_roll_frame_count)
        recorder = start_recorder()
        if recorder.stdout is None:
            log("Microphone stream could not be opened")
            stop_recorder()
            time.sleep(2)
            continue

        while running and recorder.poll() is None:
            raw = read_frame(recorder.stdout)
            if len(raw) != FRAME_BYTES:
                break
            recent_audio.append(raw)
            frame = np.frombuffer(raw, dtype=np.int16)
            predictions = model.predict(frame)
            score = max((float(value) for value in predictions.values()), default=0.0)
            if score >= THRESHOLD and not manual_active():
                log(f"Hey Jarvis detected (confidence {score:.2f})")
                status_emit(
                    'listening', 'Wake phrase detected. Listening.',
                    result='running', started=str(time.time()), transcript='', reply='',
                    speaker='Pending', attention='', wake_direction='pending',
                )
                try:
                    open_status_window()
                except OSError:
                    pass
                run_conversation(model, tuple(recent_audio))
                break

        stop_recorder()
        if running:
            time.sleep(1)

    log("Wake listener stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
