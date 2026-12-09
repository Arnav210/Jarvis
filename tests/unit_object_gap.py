"""3D surface-gap math using synthetic metric depth and masks."""
import unittest

import numpy as np

from jarvis.vision.object_gap import camera_intrinsics, metric_depth_from_model, surface_gap


class ObjectGapTests(unittest.TestCase):
    def test_metric_depth_uses_diagonal_fov_scale(self):
        depth, intrinsics = metric_depth_from_model(np.full((40, 100), 3, dtype=np.float32), 90)
        focal = np.hypot(100, 40) / 2
        self.assertAlmostEqual(float(intrinsics[0, 0]), focal, places=4)
        self.assertAlmostEqual(float(depth[0, 0]), 3 * focal / 300, places=5)

    def test_parallel_surfaces_return_known_three_dimensional_gap(self):
        depth = np.full((40, 100), 2, dtype=np.float32)
        first, second = np.zeros_like(depth, dtype=bool), np.zeros_like(depth, dtype=bool)
        first[10:30, 10:30] = True
        second[10:30, 40:60] = True
        intrinsics = np.array([[50, 0, 49.5], [0, 50, 19.5], [0, 0, 1]], dtype=np.float32)
        result = surface_gap(depth, first, second, intrinsics)
        self.assertAlmostEqual(result['gap_m'], 0.52, places=5)
        self.assertEqual(result['minimum_m'], result['gap_m'])

    def test_depth_difference_contributes_to_surface_gap(self):
        depth = np.full((30, 80), 2, dtype=np.float32)
        depth[:, 50:] = 3
        first, second = np.zeros_like(depth, dtype=bool), np.zeros_like(depth, dtype=bool)
        first[5:25, 10:30] = True
        second[5:25, 50:70] = True
        result = surface_gap(depth, first, second, camera_intrinsics(80, 30, 90))
        self.assertGreater(result['gap_m'], 0)

    def test_invalid_fov_and_empty_masks_are_rejected(self):
        with self.assertRaises(ValueError):
            camera_intrinsics(100, 80, 180)
        depth = np.ones((20, 20), dtype=np.float32)
        mask = np.zeros_like(depth, dtype=bool)
        with self.assertRaisesRegex(ValueError, 'valid depth pixels'):
            surface_gap(depth, mask, mask, camera_intrinsics(20, 20, 70))


if __name__ == '__main__':
    unittest.main()