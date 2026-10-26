"""1080p JPEG transport checks using synthetic frames, never camera hardware."""
import importlib.util
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
FFMPEG = shutil.which('ffmpeg')


@unittest.skipUnless(FFMPEG, 'ffmpeg is required for synthetic JPEG transport checks')
class CameraJpegTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jpeg = subprocess.check_output([
            FFMPEG, '-nostdin', '-hide_banner', '-loglevel', 'error',
            '-f', 'lavfi', '-i', 'testsrc2=size=1920x1080:rate=1',
            '-frames:v', '1', '-c:v', 'mjpeg', '-threads', '1', '-q:v', '2',
            '-f', 'image2pipe', '-'], timeout=15)

    def environment(self, root):
        tools = root / 'bin'
        tools.mkdir()
        date = tools / 'date'
        date.write_text('#!/bin/bash\nif [[ "$1" == +%u ]]; then echo 1; else exec /bin/date "$@"; fi\n')
        date.chmod(0o700)
        systemctl = tools / 'systemctl'
        systemctl.write_text('#!/bin/bash\nexit 1\n')
        systemctl.chmod(0o700)
        return dict(os.environ, JARVIS_HOME=str(root), XDG_RUNTIME_DIR=str(root),
                    PATH=str(tools)+':'+os.environ['PATH'])

    def test_shared_capture_preserves_native_1080p_jpeg_bytes(self):
        jpeg = self.jpeg
        body = (b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ' +
                str(len(jpeg)).encode() + b'\r\n\r\n' + jpeg + b'\r\n') * 3 + b'--frame--\r\n'
        class SyntheticFeed(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=frame')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), SyntheticFeed)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                env = self.environment(root)
                env['JARVIS_CAMERA_STREAM_URL'] = f'http://127.0.0.1:{server.server_port}/stream.mjpg'
                result = subprocess.run([str(ROOT/'bin/jarvis-camera')], env=env,
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                pictures = list((root/'Footage').glob('*.jpg'))
                self.assertEqual(len(pictures), 1)
                self.assertEqual(pictures[0].read_bytes(), jpeg)
                self.assertEqual(pictures[0].stat().st_mode & 0o777, 0o600)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_feed_parser_keeps_large_jpeg_frames_across_read_boundaries(self):
        spec = importlib.util.spec_from_file_location('feed_under_test', ROOT/'src/jarvis/vision/jarvis_camera_feed.py')
        feed = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(feed)
        stopped = []
        feed.server = SimpleNamespace(shutdown=lambda: stopped.append(True))
        self.assertGreater(len(self.jpeg), 65536)
        feed.capture(SimpleNamespace(stdout=io.BytesIO(b'prefix'+self.jpeg+self.jpeg)))
        self.assertEqual(feed.sequence, 2)
        self.assertEqual(feed.frame, self.jpeg)
        self.assertTrue(feed.finished)
        self.assertEqual(stopped, [True])

    def test_direct_fallback_requests_native_1080p_without_reencoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = self.environment(root)
            env['JARVIS_CAMERA_STREAM_URL'] = ''
            (root/'source.jpg').write_bytes(self.jpeg)
            fake = root/'bin/ffmpeg'
            fake.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$JARVIS_HOME/args"\ncp "$JARVIS_HOME/source.jpg" "${@: -1}"\n')
            fake.chmod(0o700)
            result = subprocess.run([str(ROOT/'bin/jarvis-camera')], env=env,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            args = (root/'args').read_text().splitlines()
            self.assertEqual(args[args.index('-video_size')+1], '1920x1080')
            self.assertEqual(args[args.index('-input_format')+1], 'mjpeg')
            self.assertEqual(args[args.index('-c:v')+1], 'copy')
            self.assertNotIn('-q:v', args)


if __name__ == '__main__':
    unittest.main()
