import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('sam3_queue', Path(__file__).resolve().parents[1] / 'bin/sam3_queue.py')
queue = importlib.util.module_from_spec(spec)
spec.loader.exec_module(queue)


class StopWorker(Exception):
    pass


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'Footage').mkdir()
        (self.root / 'Masks/runs').mkdir(parents=True)

    def capture(self, stamp):
        path = self.root / 'Footage' / (stamp + '.jpg')
        path.write_bytes(b'fixture')
        os.utime(path, (time.time() - 60,) * 2)
        return path

    def complete(self, image):
        folder = self.root / 'Masks/runs' / image.stem
        folder.mkdir(exist_ok=True)
        for name in ('original.jpg', 'combined_overlay.png', 'raw.png', 'overlay.png'):
            (folder / name).write_bytes(b'fixture')
        (folder / 'manifest.json').write_text(json.dumps(dict(
            source_image=str(image), captured_at=image.stem, saved_original='original.jpg',
            detections=[dict(raw_mask='raw.png', overlay='overlay.png')])) )
        return folder

    def test_restart_recovers_partial_but_skips_complete(self):
        first = self.capture('2026-10-26_13-10-00_396036')
        second = self.capture('2026-10-26_13-30-00_360930')
        self.complete(first)
        (self.root / 'Masks/runs' / second.stem).mkdir()
        self.assertEqual(queue.pending(self.root, queue.results(self.root), '2026-10-01'), [second])
        self.complete(second)
        self.assertEqual(queue.pending(self.root, queue.results(self.root), '2026-10-01'), [])

    def test_missing_mask_requires_recovery(self):
        image = self.capture('2026-10-26_13-10-00_396036')
        folder = self.complete(image)
        (folder / 'raw.png').unlink()
        self.assertEqual(queue.results(self.root), {})

    def test_backfill_never_leaves_latest_pointing_backwards(self):
        old = self.capture('2026-10-26_13-10-00_396036')
        new = self.capture('2026-10-27_09-00-00_809709')
        self.complete(new)
        queue.latest(self.root, queue.results(self.root))
        self.complete(old)
        queue.latest(self.root, queue.results(self.root))
        self.assertEqual((self.root / 'Masks/latest').resolve().name, new.stem)

    def test_capture_still_being_written_is_deferred(self):
        image = self.capture('2026-10-26_13-10-00_396036')
        os.utime(image, None)
        self.assertEqual(queue.pending(self.root, {}, '2026-10-01'), [])

    def test_failure_is_persisted_for_retry(self):
        image = self.capture('2026-10-26_13-10-00_396036')
        with patch.object(queue, 'ROOT', self.root), patch.dict(os.environ, {'SAM3_QUEUE_SINCE': '2026-10-01'}), patch.object(queue, 'analyze', return_value=1) as call, patch.object(queue.time, 'sleep', side_effect=StopWorker):
            with self.assertRaises(StopWorker):
                queue.main()
        status = json.loads((self.root / 'logs/sam3-queue/status.json').read_text())
        self.assertEqual(call.call_count, 1)
        self.assertIn(image.name, status['pending'])
        self.assertEqual(status['failures'][image.name]['attempts'], 1)
        self.assertGreater(status['failures'][image.name]['retry_after'], time.time())

    def test_backfill_does_not_emit_inventory_alerts(self):
        old = self.capture('2026-10-26_13-10-00_396036')
        new = self.capture('2026-10-27_09-00-00_809709')
        self.complete(new)
        def analyze(image, env):
            self.complete(image)
            return 0
        with patch.object(queue, 'ROOT', self.root), patch.dict(os.environ, {'SAM3_QUEUE_SINCE': '2026-10-01'}), patch.object(queue, 'analyze', side_effect=analyze) as call, patch.object(queue.subprocess, 'call') as monitor, patch.object(queue.time, 'sleep', side_effect=StopWorker):
            with self.assertRaises(StopWorker):
                queue.main()
        self.assertEqual(call.call_count, 1)
        self.assertEqual((self.root / 'Masks/latest').resolve().name, new.stem)
        monitor.assert_not_called()


    def test_model_is_loaded_once_for_successive_images(self):
        from types import SimpleNamespace
        model = object()
        loader = SimpleNamespace(exec_module=lambda module: None)
        module = SimpleNamespace(load_model=lambda: (model, 1008), process_image=lambda *args: None)
        from unittest.mock import Mock
        module.load_model = Mock(return_value=(model, 1008))
        module.process_image = Mock()
        env = dict(OMP_NUM_THREADS='2', MKL_NUM_THREADS='2', MALLOC_ARENA_MAX='2')
        with patch.object(queue, '_analyzer', None), patch('importlib.util.spec_from_file_location', return_value=SimpleNamespace(loader=loader)), patch('importlib.util.module_from_spec', return_value=module):
            self.assertEqual(queue.analyze(Path('first.jpg'), env), 0)
            self.assertEqual(queue.analyze(Path('second.jpg'), env), 0)
        module.load_model.assert_called_once()
        self.assertEqual(module.process_image.call_count, 2)
        self.assertTrue(all(call.args[1] is model for call in module.process_image.call_args_list))


if __name__ == '__main__':
    unittest.main()
