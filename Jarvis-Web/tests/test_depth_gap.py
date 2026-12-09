"""Depth-gap endpoint checks using synthetic captures and metric-depth artifacts."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import numpy as np
from fastapi import HTTPException
from PIL import Image
from jarvis.vision.object_gap import camera_intrinsics

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
spec = importlib.util.spec_from_file_location(
    'depth_gap_test_server', Path(__file__).resolve().parents[1] / 'backend' / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class DepthGapEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        server.RUNS_DIR = self.root / 'runs'
        self.run = server.RUNS_DIR / 'synthetic'
        masks = self.run / 'raw_masks'
        masks.mkdir(parents=True)
        Image.new('RGB', (100, 80)).save(self.run / 'original.png')
        first, second = Image.new('L', (100, 80)), Image.new('L', (100, 80))
        first.paste(255, (10, 10, 30, 70))
        second.paste(255, (40, 10, 60, 70))
        first.save(masks / 'person_0.png')
        second.save(masks / 'phone_0.png')
        manifest = {'saved_original': 'original.png', 'detections': [
            {'prompt': 'person', 'index': 0, 'score': .9, 'box': [10, 10, 30, 70],
             'raw_mask': 'raw_masks/person_0.png'},
            {'prompt': 'phone', 'index': 0, 'score': .8, 'box': [40, 10, 60, 70],
             'raw_mask': 'raw_masks/phone_0.png'}]}
        (self.run / 'manifest.json').write_text(json.dumps(manifest))
        intrinsics = camera_intrinsics(100, 80, 90)
        with (self.run / 'depth_gap.npz').open('wb') as stream:
            np.savez_compressed(stream, depth=np.full((80, 100), 2, dtype=np.float32),
                                intrinsics=intrinsics, diagonal_fov_degrees=90.)

    def test_selected_masks_return_surface_gap(self):
        result = server.measure_depth_gap('synthetic', server.DepthGapRequest(detection_ids=[0, 1]))
        focal = camera_intrinsics(100, 80, 90)[0, 0]
        self.assertAlmostEqual(result['gap_m'], 26 / focal, places=5)
        self.assertEqual([item['category'] for item in result['objects']], ['person', 'phone'])
        self.assertTrue(result['estimate'])
        self.assertEqual(result['diagonal_fov_degrees'], 90)

    def test_pair_must_contain_two_distinct_detections(self):
        with self.assertRaises(HTTPException) as error:
            server.measure_depth_gap('synthetic', server.DepthGapRequest(detection_ids=[0, 0]))
        self.assertEqual(error.exception.status_code, 400)

    def test_missing_depth_artifact_is_reported(self):
        (self.run / 'depth_gap.npz').unlink()
        with self.assertRaises(HTTPException) as error:
            server.measure_depth_gap('synthetic', server.DepthGapRequest(detection_ids=[0, 1]))
        self.assertEqual(error.exception.status_code, 409)

    def test_corrupt_depth_artifact_is_reported(self):
        with patch('numpy.load', side_effect=zipfile.BadZipFile('corrupt archive')):
            with self.assertRaises(HTTPException) as error:
                server.measure_depth_gap('synthetic', server.DepthGapRequest(detection_ids=[0, 1]))
        self.assertEqual(error.exception.status_code, 409)


if __name__ == '__main__':
    unittest.main()