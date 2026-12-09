"""Recover incomplete captures from disk; completed manifests are the queue ledger."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(os.environ.get('JARVIS_ROOT', Path.home() / 'Jarvis'))
STAMP = re.compile(r'^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(?:_\d{6})?$')


def results(root):
    found = {}
    for path in (root / 'Masks/runs').glob('*/manifest.json'):
        try:
            data = json.loads(path.read_text())
            source = Path(data['source_image']).name
            if not (path.parent / data['saved_original']).is_file():
                continue
            if not (path.parent / 'combined_overlay.png').is_file():
                continue
            if any(not (path.parent / d[k]).is_file()
                   for d in data['detections'] for k in ('raw_mask', 'overlay')):
                continue
            found[source] = (data, path.parent)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def pending(root, completed, since):
    return sorted(p for p in (root / 'Footage').iterdir()
                  if p.is_file() and p.suffix.lower() in ('.jpg', '.jpeg')
                  and STAMP.fullmatch(p.stem) and p.name[:10] >= since
                  and p.name not in completed and time.time() - p.stat().st_mtime > 15)


def latest(root, completed):
    if not completed:
        return
    _, folder = max(completed.values(), key=lambda pair: pair[0]['captured_at'])
    temp = root / 'Masks' / ('.queue-latest-' + str(os.getpid()))
    temp.unlink(missing_ok=True)
    temp.symlink_to(folder.relative_to(root / 'Masks'), target_is_directory=True)
    temp.replace(root / 'Masks/latest')


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2) + '\n')
    tmp.replace(path)


_analyzer = None


def analyze(image, env):
    global _analyzer
    import ctypes
    import gc
    import importlib.util
    import traceback
    for name in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'MALLOC_ARENA_MAX'):
        os.environ.setdefault(name, env[name])
    try:
        if _analyzer is None:
            spec = importlib.util.spec_from_file_location('sam3_runner', ROOT / 'src/jarvis/vision/sam3_process.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            model, resolution = module.load_model()
            _analyzer = (module, model, resolution)
        module, model, resolution = _analyzer
        module.process_image(image, model, resolution)
        return 0
    except Exception:
        traceback.print_exc()
        return 1
    finally:
        gc.collect()
        ctypes.CDLL(None).malloc_trim(0)


def main():
    state_dir = ROOT / 'logs/sam3-queue'
    state_dir.mkdir(parents=True, exist_ok=True)
    lock = (state_dir / 'worker.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        run(state_dir)
    finally:
        lock.close()


def run(state_dir):
    completed = results(ROOT)
    latest(ROOT, completed)
    dates = [name[:10] for name in completed if STAMP.fullmatch(Path(name).stem)]
    since = os.environ.get('SAM3_QUEUE_SINCE', min(dates) if dates else time.strftime('%Y-%m-%d'))
    watermark = max((name for name in completed if STAMP.fullmatch(Path(name).stem)), default='')
    state_path = state_dir / 'status.json'
    try:
        failures = json.loads(state_path.read_text()).get('failures', {})
    except (OSError, ValueError):
        failures = {}
    python = str(Path.home() / 'miniconda3/envs/sam3/bin/python')
    env = os.environ.copy()
    env.setdefault('OMP_NUM_THREADS', '2')
    env.setdefault('MKL_NUM_THREADS', '2')
    env.setdefault('MALLOC_ARENA_MAX', '2')
    print(f'Persistent SAM3 queue scanning since {since}; existing results={len(completed)}', flush=True)
    while True:
        completed = results(ROOT)
        work = pending(ROOT, completed, since)
        failures = {k: v for k, v in failures.items() if k not in completed}
        status = dict(updated_at=time.time(), since=since, pending=[p.name for p in work],
                      completed=len(completed), current=None, failures=failures)
        save(state_path, status)
        ready = [p for p in work if failures.get(p.name, {}).get('retry_after', 0) <= time.time()]
        if not ready:
            time.sleep(15)
            continue
        # New captures stay current while older missed captures drain between intervals.
        fresh = [p for p in ready if p.name > watermark]
        image = fresh[0] if fresh else ready[-1]
        status['current'] = image.name
        save(state_path, status)
        print(f'Analyzing {image.name}; pending={len(work)}', flush=True)
        with (state_dir / 'inference.lock').open('a') as inference_lock:
            fcntl.flock(inference_lock, fcntl.LOCK_EX)
            code = analyze(image, env)
        completed = results(ROOT)
        if code == 0 and image.name in completed:
            latest(ROOT, completed)
            if image.name > watermark:
                monitor = subprocess.call([python, '-u', str(ROOT / 'src/jarvis/vision/object_monitor.py')], env=env)
                if monitor:
                    print(f'WARNING inventory monitor exit={monitor}', flush=True)
                watermark = image.name
            failures.pop(image.name, None)
            print(f'Queue completed {image.name}', flush=True)
        else:
            attempts = failures.get(image.name, {}).get('attempts', 0) + 1
            failures[image.name] = dict(attempts=attempts, exit_code=code,
                                       retry_after=time.time() + min(3600, 60 * 2 ** min(attempts - 1, 6)))
            latest(ROOT, completed)
            print(f'Queue retry scheduled {image.name}: exit={code}, attempts={attempts}', flush=True)


if __name__ == '__main__':
    main()
