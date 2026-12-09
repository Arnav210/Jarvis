#!/usr/bin/env python3
"""Show the recognized speaker's color while playing a Jarvis response."""
import argparse
import contextlib
import fcntl
from functools import partial
import importlib.util
import io
import os
from pathlib import Path
import signal
import subprocess
import sys


SPEAKER_COLORS = {"Arnav": 0xFFB450, "Soni": 0xB947B6, "Xavier": 0x228B22}
SINGLE_COLOR_EFFECT = 3
RING_EFFECT = 5
RING_LED_COUNT = 12
RING_BAR_WIDTH = 2
RING_WHITE = 0x909090
RING_STEP_SECONDS = 0.12
VENDOR_DRIVER = (
    Path.home() / "reSpeaker_XVF3800_USB_4MIC_ARRAY/python_control/xvf_host.py"
)
LED_ERRORS = (ImportError, OSError, RuntimeError, ValueError)


def open_respeaker():
    spec = importlib.util.spec_from_file_location("xvf_host", VENDOR_DRIVER)
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    device = driver.find()
    if device is None:
        raise RuntimeError("ReSpeaker XVF3800 not found")
    return device


def write_ring_frame(device, color, position):
    pixels = [RING_WHITE] * RING_LED_COUNT
    for offset in range(RING_BAR_WIDTH):
        pixels[(position + offset) % RING_LED_COUNT] = color
    with contextlib.redirect_stdout(io.StringIO()):
        device.write("LED_RING_COLOR", pixels)


def restore_color(device, effect, color, ring):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                if ring is not None:
                    device.write("LED_RING_COLOR", ring)
            finally:
                try:
                    device.write("LED_COLOR", color)
                finally:
                    device.write("LED_EFFECT", effect)
    except LED_ERRORS as error:
        print(f"ReSpeaker LED restore: {error}", file=sys.stderr)


@contextlib.contextmanager
def response_color(speaker):
    color = SPEAKER_COLORS.get(speaker)
    if color is None:
        yield
        return

    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    with contextlib.ExitStack() as cleanup:
        draw_frame = None
        try:
            lock = cleanup.enter_context((runtime_dir / "jarvis-respeaker-led.lock").open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            device = open_respeaker()
            cleanup.callback(device.close)
            device.TIMEOUT = 500
            with contextlib.redirect_stdout(io.StringIO()):
                previous_effect = device.read("LED_EFFECT")
                previous_color = device.read("LED_COLOR")
                previous_ring = None
                if tuple(device.read("VERSION")) >= (2, 0, 7):
                    previous_ring = device.read("LED_RING_COLOR")
                cleanup.callback(restore_color, device, previous_effect, previous_color, previous_ring)
                if previous_ring is None:
                    device.write("LED_COLOR", [color])
                    device.write("LED_EFFECT", [SINGLE_COLOR_EFFECT])
                else:
                    write_ring_frame(device, color, 0)
                    device.write("LED_EFFECT", [RING_EFFECT])
                    draw_frame = partial(write_ring_frame, device, color)
        except LED_ERRORS as error:
            cleanup.close()
            print(f"ReSpeaker LED: {error}", file=sys.stderr)

        yield draw_frame


def play_response(command, draw_frame):
    if draw_frame is None:
        return subprocess.run(command, check=False).returncode

    with subprocess.Popen(command) as playback:
        position = 0
        try:
            while True:
                try:
                    return playback.wait(timeout=RING_STEP_SECONDS)
                except subprocess.TimeoutExpired:
                    position = (position + 1) % RING_LED_COUNT
                try:
                    draw_frame(position)
                except LED_ERRORS as error:
                    print(f"ReSpeaker LED animation: {error}", file=sys.stderr)
                    return playback.wait()
        except BaseException:
            playback.kill()
            raise


def stop_on_term(signum, _frame):
    raise SystemExit(128 + signum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("speaker")
    parser.add_argument("playback", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not args.playback:
        parser.error("a playback command is required")

    signal.signal(signal.SIGTERM, stop_on_term)
    with response_color(args.speaker) as draw_frame:
        result = play_response(args.playback, draw_frame)
    return result if result >= 0 else 128 - result


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except OSError as error:
        print(f"Jarvis playback: {error}", file=sys.stderr)
        sys.exit(1)
