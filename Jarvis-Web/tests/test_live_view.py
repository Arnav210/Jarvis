"""Live view uses synthetic in-memory frames; no camera, microphone, or disk capture."""
from io import BytesIO
from PIL import Image
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'backend'))
spec = importlib.util.spec_from_file_location('live_test_server', Path(__file__).resolve().parents[1]/'backend/server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from onboarding_support import trained_browser, temporary_settings


class SyntheticFeed:
    def __init__(self, chunks, content_type='multipart/x-mixed-replace; boundary=frame'):
        self.chunks = iter(chunks)
        self.headers = {'Content-Type': content_type}
        self.closed = False
    def read1(self, size):
        item = next(self.chunks, b'')
        if isinstance(item, Exception):
            raise item
        return item
    def close(self):
        self.closed = True


class LiveViewTests(unittest.TestCase):
    def setUp(self):
        temporary_settings(self)

    def test_stream_is_video_only_and_resizes_only_the_website_preview(self):
        source = BytesIO()
        Image.new('RGB', (2560, 1440), (40, 100, 160)).save(source, format='JPEG')
        jpeg = source.getvalue()
        feed = SyntheticFeed([jpeg])
        with patch.object(server, 'FACE_BLUR_ENABLED', False), patch.object(server, 'urlopen', return_value=feed) as connect, patch.object(server.subprocess, 'Popen', side_effect=AssertionError('Do not start a camera or microphone')):
            with trained_browser(self, TestClient(server.app)) as client:
                response = client.get('/api/live/stream.mjpg?url=https://invalid.example')
        self.assertEqual(response.status_code, 200)
        preview = response.content.split(b'\r\n\r\n', 1)[1].rsplit(b'\r\n', 1)[0]
        with Image.open(BytesIO(preview)) as image:
            self.assertEqual(image.size, (1280, 720))
        self.assertNotEqual(jpeg, preview)
        self.assertIn('image/jpeg', response.text)
        self.assertNotIn('audio/', response.text)
        self.assertEqual(response.headers['cache-control'], 'private, no-store')
        self.assertEqual(response.headers['x-accel-buffering'], 'no')
        connect.assert_called_once_with('http://127.0.0.1:8766/stream.mjpg', timeout=8)
        self.assertTrue(feed.closed)

    def test_preview_preserves_aspect_ratio_and_does_not_upscale(self):
        for size, expected in [((640, 360), (640, 360)), ((1080, 1920), (405, 720)), ((1920, 1080), (1280, 720))]:
            with self.subTest(size=size):
                source = BytesIO()
                Image.new('RGB', size, (40, 100, 160)).save(source, format='JPEG')
                original = source.getvalue()
                preview = server.live_preview_jpeg(original)
                with Image.open(BytesIO(preview)) as image:
                    self.assertEqual(image.size, expected)
                with Image.open(BytesIO(original)) as image:
                    self.assertEqual(image.size, size)

    def test_invalid_preview_stops_and_closes_source(self):
        feed = SyntheticFeed([b'\xff\xd8invalid\xff\xd9'])
        self.assertEqual(list(server.live_frames(feed, transform=server.live_preview_jpeg)), [])
        self.assertTrue(feed.closed)

    def test_unavailable_feed_returns_retryable_error(self):
        with patch.object(server, 'FACE_BLUR_ENABLED', False), patch.object(server, 'urlopen', side_effect=OSError('offline')):
            with trained_browser(self, TestClient(server.app)) as client:
                response = client.get('/api/live/stream.mjpg')
        self.assertEqual(response.status_code, 503)
        self.assertIn('unavailable', response.json()['detail'])
        self.assertIn('no-store', response.headers['cache-control'])

    def test_unexpected_upstream_content_is_not_forwarded(self):
        feed = SyntheticFeed([b'not a video'], 'text/html')
        with patch.object(server, 'FACE_BLUR_ENABLED', False), patch.object(server, 'urlopen', return_value=feed):
            with trained_browser(self, TestClient(server.app)) as client:
                response = client.get('/api/live/stream.mjpg')
        self.assertEqual(response.status_code, 503)
        self.assertTrue(feed.closed)
        self.assertNotIn(b'not a video', response.content)

    def test_face_privacy_cannot_be_bypassed_by_live_view(self):
        with patch.object(server, 'FACE_BLUR_ENABLED', True), patch.object(server, 'urlopen') as connect:
            with trained_browser(self, TestClient(server.app)) as client:
                response = client.get('/api/live/stream.mjpg')
        self.assertEqual(response.status_code, 503)
        connect.assert_not_called()

    def test_marker_boundaries_and_noise_do_not_corrupt_frames(self):
        first, second = b'\xff\xd8first\xff\xd9', b'\xff\xd8second\xff\xd9'
        feed = SyntheticFeed([b'headers\xff', b'\xd8first\xff', b'\xd9\r\n'+second])
        parts = list(server.live_frames(feed))
        self.assertEqual(len(parts), 2)
        self.assertIn(first, parts[0]); self.assertIn(second, parts[1])
        self.assertTrue(feed.closed)

    def test_preview_forwards_every_source_frame_without_five_fps_limit(self):
        frames = [b'\xff\xd8'+str(i).encode()+b'\xff\xd9' for i in range(6)]
        feed = SyntheticFeed(frames)
        parts = list(server.live_frames(feed))
        self.assertEqual(len(parts), len(frames))
        for part, frame in zip(parts, frames):
            self.assertIn(frame, part)

    def test_disconnect_closes_the_upstream_connection(self):
        feed = SyntheticFeed([b'\xff\xd8frame\xff\xd9'])
        stream = server.live_frames(feed)
        next(stream)
        stream.close()
        self.assertTrue(feed.closed)

    def test_oversized_or_broken_frames_are_not_forwarded(self):
        feed = SyntheticFeed([b'\xff\xd8'+b'x'*20])
        with patch.object(server, 'MAX_LIVE_FRAME_BYTES', 8):
            self.assertEqual(list(server.live_frames(feed)), [])
        self.assertTrue(feed.closed)

    def test_upstream_read_failure_closes_cleanly(self):
        feed = SyntheticFeed([TimeoutError('no video')])
        self.assertEqual(list(server.live_frames(feed)), [])
        self.assertTrue(feed.closed)


if __name__ == '__main__':
    unittest.main()
