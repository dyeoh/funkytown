"""Copy every Lie Detector minigame round recorded on the VMs into a local dataset folder.

Each round lives on its VM as logs/minigames/<YYYYmmdd_HHMMSS>_<family>/ (full-rate
frames, frames.jsonl, detected.png, the solver's logs) and is pruned there after
30 rounds / 4 GB, so this keeps the permanent copy:

    python tools/pull_minigames.py --dest ../bubut/datasets/raw_recordings

-> <dest>/<vm>/<round>/. Rounds already copied (same file count) are skipped,
so it is safe to run any time. Read-only on the VMs (status server GETs).

The crops of near misses of the Lie Detector notice (logs/debug/starburst_near,
the newest 50 on the VM) are copied too, to <dest>/<vm>/_starburst_near/.
"""

import argparse
import json
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor

VMS = {'maple': 'http://10.0.100.10:8377', 'maple2': 'http://10.0.100.11:8377'}
EXTRA_FOLDERS = {'debug/starburst_near': '_starburst_near'}   # served key -> folder under <dest>/<vm>
# A figure round is recorded raw into this file and turned into its images after the round
# (burst_recorder.convert_raw): never copied, and a round that still has it is not finished.
RAW_FILE = 'frames.bin'
TIMEOUT_S = 30
WORKERS = 16


def _get(url):
    with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response:
        return response.read()


def pull(vm, base, dest):
    """Copy the VM's rounds not yet in DEST/<vm>; returns the rounds copied."""
    try:
        listing = json.loads(_get(f'{base}/debug'))
    except OSError as e:
        print(f'[{vm}] unreachable: {e}')
        return []
    copied = []
    for key, files in sorted(listing.items()):
        if not key.startswith('minigame/'):
            continue
        name = key.split('/', 1)[1]
        if RAW_FILE in files:
            print(f'[{vm}] {name}: its images are still being written on the VM, not copied yet')
            continue
        target = os.path.join(dest, vm, name)
        have = os.listdir(target) if os.path.isdir(target) else []
        if len(have) >= len(files):
            continue
        fetched = _fetch(base, key, [f for f in files if f not in have], target)
        print(f'[{vm}] {name}: {fetched} file(s) -> {target}')
        copied.append(name)
    for key, folder in EXTRA_FOLDERS.items():
        target = os.path.join(dest, vm, folder)
        have = set(os.listdir(target)) if os.path.isdir(target) else set()
        missing = [f for f in listing.get(key, []) if f not in have]   # the VM prunes: keep what we have
        if missing:
            print(f'[{vm}] {key}: {_fetch(base, key, missing, target)} file(s) -> {target}')
    return copied


def _fetch(base, key, files, target):
    """Download FILES of the served folder KEY into TARGET; returns how many."""
    os.makedirs(target, exist_ok=True)

    def fetch(file_name):
        data = _get(f'{base}/debug/file?path={key}/{file_name}')
        with open(os.path.join(target, file_name), 'wb') as fh:
            fh.write(data)
    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(fetch, files))
    return len(files)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--dest', required=True, help='dataset folder, e.g. ../bubut/datasets/raw_recordings')
    parser.add_argument('--vm', choices=sorted(VMS), help='one VM only')
    args = parser.parse_args()
    for vm, base in VMS.items():
        if args.vm and vm != args.vm:
            continue
        rounds = pull(vm, base, args.dest)
        print(f'[{vm}] {len(rounds)} new round(s)')


if __name__ == '__main__':
    main()
