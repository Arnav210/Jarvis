
# Allow the dedicated runtime interpreters to execute this source file directly.
if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import os
import time
import glob
from pathlib import Path
import cv2
import torch
import numpy as np
from depth_anything_3.api import DepthAnything3
from jarvis.vision.object_gap import metric_depth_from_model

RUNS_DIR = str(Path(__file__).resolve().parents[3] / "Masks" / "runs")
EDGE_ERODE_PX = 3
MIN_PIXELS = 15
DIAGONAL_FOV_DEGREES = float(os.environ.get("JARVIS_CAMERA_DIAGONAL_FOV_DEGREES", "90"))

print("Initializing Depth-Anything-3 Service...", flush=True)
device = torch.device("cpu")  # Switch to "cuda" if using a GPU
print("Loading Depth Anything 3 model...", flush=True)
model = DepthAnything3.from_pretrained("depth-anything/DA3Metric-Large").to(device)
model.eval()
print("Model loaded successfully. Watching for new runs...", flush=True)

processed_runs = set()

def read_mask(path):
    img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if img is None:
        return None
    if img.ndim == 3 and img.shape[2] == 4:
        return img[:, :, 3] > 0
    if img.ndim == 3:
        return img.max(axis=2) > 0
    return img > 0

def measure_object(depth, mask):
    mask = cv2.resize(mask.astype(np.uint8), (depth.shape[1], depth.shape[0]), interpolation=cv2.INTER_NEAREST).astype(bool)
    kernel = np.ones((2 * EDGE_ERODE_PX + 1, 2 * EDGE_ERODE_PX + 1), np.uint8)
    eroded = cv2.erode(mask.astype(np.uint8), kernel).astype(bool)
    if eroded.sum() >= MIN_PIXELS:
        mask = eroded

    values = depth[mask]
    values = values[np.isfinite(values) & (values > 0)]
    if values.size < MIN_PIXELS:
        return None
    return float(np.median(values)), float(np.percentile(values, 5)), int(values.size)

def process_runs():
    # Find all timestamped run directories
    run_folders = [f for f in glob.glob(os.path.join(RUNS_DIR, "*")) if os.path.isdir(f)]

    for run_folder in run_folders:
        if run_folder in processed_runs:
            continue

        original_candidates = sorted(glob.glob(os.path.join(run_folder, "original.*")))
        original_img_path = original_candidates[0] if original_candidates else None
        raw_masks_dir = os.path.join(run_folder, "raw_masks")

        # Ensure SAM 3 has finished writing the files for this run
        if not original_img_path or not os.path.exists(raw_masks_dir):
            continue

        print(f"\n[Service] New SAM 3 run detected: {run_folder}", flush=True)

        image = cv2.imread(original_img_path)
        if image is None:
            print(f"Error: Could not read {original_img_path}")
            continue

        # Convert DA3Metric's focal-relative output to metric depth and persist it
        # so the web inspector can measure a selected pair without reloading DA3.
        print("Running Depth-Anything-3 inference...", flush=True)
        prediction = model.inference([original_img_path])
        depth_map, intrinsics = metric_depth_from_model(
            prediction.depth[0], DIAGONAL_FOV_DEGREES)
        artifact = os.path.join(run_folder, "depth_gap.npz")
        temporary = artifact + ".tmp"
        with open(temporary, "wb") as stream:
            np.savez_compressed(stream, depth=depth_map, intrinsics=intrinsics,
                                diagonal_fov_degrees=DIAGONAL_FOV_DEGREES)
        os.replace(temporary, artifact)

        # Process individual raw masks inside the run folder
        mask_paths = glob.glob(os.path.join(raw_masks_dir, "*.png"))
        for mask_path in mask_paths:
            mask_name = os.path.basename(mask_path)
            label, _, index = mask_name.rpartition("_")
            if not label or not index.removesuffix(".png").isdigit():
                continue
            label, index = label, index.removesuffix(".png")

            mask = read_mask(mask_path)
            if mask is None:
                continue

            metrics = measure_object(depth_map, mask)
            if metrics:
                median_d, p5_d, count = metrics
                print(f" -> Object: {mask_name} | Median Depth: {median_d:.2f}m | Pixels: {count}")

        # Mark this run folder as processed so it doesn't repeat
        processed_runs.add(run_folder)

if __name__ == "__main__":
    try:
        while True:
            process_runs()
            time.sleep(2)  # Check for new runs every 2 seconds
    except KeyboardInterrupt:
        print("\nDepth service stopped.")
