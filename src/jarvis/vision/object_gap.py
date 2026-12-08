"""Metric-depth and 3D surface-gap helpers for segmented objects."""
import math

import numpy as np


MAX_SURFACE_POINTS = 1024
MIN_SURFACE_PIXELS = 8


def camera_intrinsics(width, height, diagonal_fov_degrees):
    if width <= 0 or height <= 0 or not math.isfinite(diagonal_fov_degrees):
        raise ValueError('Image dimensions and camera field of view must be valid')
    if not 10 <= diagonal_fov_degrees <= 150:
        raise ValueError('Diagonal camera field of view must be between 10 and 150 degrees')
    diagonal = math.hypot(width, height)
    focal = diagonal / (2 * math.tan(math.radians(diagonal_fov_degrees) / 2))
    return np.array([[focal, 0, (width - 1) / 2],
                     [0, focal, (height - 1) / 2],
                     [0, 0, 1]], dtype=np.float32)


def metric_depth_from_model(depth, diagonal_fov_degrees):
    """Scale DA3Metric's focal-relative output to meters using the camera FOV."""
    depth = np.asarray(depth, dtype=np.float32)
    if depth.ndim != 2 or not depth.size:
        raise ValueError('Depth model output must be a non-empty 2D array')
    intrinsics = camera_intrinsics(depth.shape[1], depth.shape[0], diagonal_fov_degrees)
    metric_depth = depth * (intrinsics[0, 0] / 300.0)
    metric_depth[~np.isfinite(metric_depth) | (metric_depth <= 0)] = 0
    return metric_depth, intrinsics


def _interior(mask, radius=1):
    height, width = mask.shape
    padded = np.pad(mask, radius, constant_values=False)
    result = mask.copy()
    for row in range(2 * radius + 1):
        for column in range(2 * radius + 1):
            result &= padded[row:row + height, column:column + width]
    return result


def _surface_points(depth, mask, intrinsics, max_points):
    if depth.ndim != 2 or mask.shape != depth.shape:
        raise ValueError('Depth map and object masks must have matching 2D dimensions')
    if intrinsics.shape != (3, 3) or not np.isfinite(intrinsics).all():
        raise ValueError('Camera intrinsics must be a finite 3 by 3 matrix')
    fx, fy = float(intrinsics[0, 0]), float(intrinsics[1, 1])
    if fx <= 0 or fy <= 0:
        raise ValueError('Camera focal lengths must be positive')

    valid = np.asarray(mask, dtype=bool)
    inner = _interior(valid)
    if inner.sum() >= MIN_SURFACE_PIXELS:
        valid = inner
    rows, columns = np.nonzero(valid & np.isfinite(depth) & (depth > 0))
    if rows.size < MIN_SURFACE_PIXELS:
        raise ValueError('Each selected object needs at least 8 valid depth pixels')
    if max_points < 1:
        raise ValueError('The surface point limit must be positive')
    if rows.size > max_points:
        sample = np.linspace(0, rows.size - 1, max_points, dtype=np.int64)
        rows, columns = rows[sample], columns[sample]

    z = depth[rows, columns].astype(np.float64)
    x = (columns - float(intrinsics[0, 2])) * z / fx
    y = (rows - float(intrinsics[1, 2])) * z / fy
    return np.column_stack((x, y, z))


def _nearest_distances(source, target):
    nearest = np.empty(len(source), dtype=np.float64)
    for start in range(0, len(source), 128):
        delta = source[start:start + 128, None, :] - target[None, :, :]
        nearest[start:start + 128] = np.sqrt(np.einsum('ijk,ijk->ij', delta, delta)).min(axis=1)
    return nearest


def surface_gap(depth, first_mask, second_mask, intrinsics, *, max_points=MAX_SURFACE_POINTS):
    """Estimate visible surface separation from two masked metric-depth point clouds."""
    depth = np.asarray(depth, dtype=np.float32)
    intrinsics = np.asarray(intrinsics, dtype=np.float64)
    first = _surface_points(depth, np.asarray(first_mask), intrinsics, max_points)
    second = _surface_points(depth, np.asarray(second_mask), intrinsics, max_points)
    nearest = np.concatenate((_nearest_distances(first, second), _nearest_distances(second, first)))
    return {
        'gap_m': float(np.percentile(nearest, 5)),
        'minimum_m': float(nearest.min()),
        'first_points': len(first),
        'second_points': len(second),
    }