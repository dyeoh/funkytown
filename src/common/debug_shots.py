"""Debug screenshots: save the current frame when a UI step fails or stalls.

Files go to ``logs/debug/<category>/<timestamp>_<label>.png`` (the newest
KEEP per category are kept). The status server lists and serves them
read-only (``/debug`` and ``/debug/file?path=...``), together with the
captcha recordings in ``logs/captcha``, so a headless VM can be debugged
without RDP or shutting it down.
"""

import os
import re
import shutil
import time

import cv2

from src.common import config

DEBUG_ROOT = os.path.join('logs', 'debug')
CAPTCHA_ROOT = os.path.join('logs', 'captcha')
MINIGAME_ROOT = os.path.join('logs', 'minigames')   # one folder per Lie Detector minigame round
KEEP_MINIGAMES = 30
MINIGAME_MAX_BYTES = 4 * 1024 ** 3                    # the oldest rounds go first past this
KEEP = 60
ROLLING = 'rolling'          # one frame every few seconds, the newest ROLLING_KEEP kept
INCIDENT = 'incident'        # rolling frames copied when something went wrong
INCIDENT_KEEP = 150          # ~10 incidents of 15 frames
SESSIONS_DIR = os.path.join(DEBUG_ROOT, 'sessions')
KEEP_SESSIONS = 10
SERVED_SUFFIXES = ('.png', '.jpg', '.json', '.jsonl', '.npz', '.log')
_SAFE = re.compile(r'[^A-Za-z0-9_.-]+')


def _served_roots():
    """URL prefix -> folder, read at call time (tests point the roots elsewhere)."""
    return {'debug': DEBUG_ROOT, 'captcha': CAPTCHA_ROOT, 'minigame': MINIGAME_ROOT}


def _clean(text):
    return _SAFE.sub('_', str(text))[:60] or 'shot'


def save(category, label, frame=None, keep=None, jpeg_quality=None, quiet=False):
    """Save ``frame`` (default: the current capture frame), keeping the newest ``keep`` (KEEP); returns the path.

    ``jpeg_quality`` writes a .jpg instead of a .png (for high-rate bursts).
    """
    if frame is None:
        frame = config.capture.frame if config.capture is not None else None
    if frame is None:
        return None
    folder = os.path.join(DEBUG_ROOT, _clean(category))
    os.makedirs(folder, exist_ok=True)
    millis = int(time.time() * 1000) % 1000
    ext = '.png' if jpeg_quality is None else '.jpg'
    path = os.path.join(folder, f"{time.strftime('%Y%m%d_%H%M%S')}{millis:03d}_{_clean(label)}{ext}")
    if jpeg_quality is None:
        cv2.imwrite(path, frame)
    else:
        cv2.imwrite(path, frame, [cv2.IMWRITE_JPEG_QUALITY, int(jpeg_quality)])
    _prune(folder, keep)
    if category != ROLLING and not quiet:
        print(f'[Debug] saved {path}')
    return path


def freeze(reason, category=ROLLING):
    """Copy ``category``'s frames to logs/debug/incident/<ts>_<reason>_<name> (kept: the newest INCIDENT_KEEP).

    The rolling buffer holds the last ~75 s, so an incident (jail, black-screen
    timeout, failed solve) always keeps frames of what led up to it, e.g. a
    Lie Detector panel the detector missed (it stays up for 60 s).
    """
    source = os.path.join(DEBUG_ROOT, _clean(category))
    if not os.path.isdir(source):
        return 0
    target = os.path.join(DEBUG_ROOT, INCIDENT)
    os.makedirs(target, exist_ok=True)
    prefix = f"{time.strftime('%Y%m%d_%H%M%S')}_{_clean(reason)}"
    names = sorted(n for n in os.listdir(source) if n.endswith('.png'))
    for name in names:
        shutil.copyfile(os.path.join(source, name), os.path.join(target, f'{prefix}_{name}'))
    _prune(target, INCIDENT_KEEP)
    print(f'[Debug] incident {reason!r}: kept {len(names)} {category} frames in {target}')
    return len(names)


def _prune(folder, keep=None):
    keep = KEEP if keep is None else keep
    names = sorted(n for n in os.listdir(folder) if n.endswith(('.png', '.jpg')))
    for name in names[:-keep]:
        try:
            os.remove(os.path.join(folder, name))
        except OSError:
            pass


def new_minigame_session(family, prune=True):
    """A new folder logs/minigames/<YYYYmmdd_HHMMSS>_<family>/ for one round's recording and solver logs.

    Rounds are never overwritten: the oldest are removed past KEEP_MINIGAMES
    rounds or MINIGAME_MAX_BYTES in all (the newest always stays).
    ``prune=False``: the folder only, at once. Pruning walks every old
    round's files and took over a second on a VM while a figure round was
    waiting for its solver (Maple 2026-12-09); the caller then calls
    prune_minigames once the round is over.
    """
    os.makedirs(MINIGAME_ROOT, exist_ok=True)
    if prune:
        prune_minigames()
    base = f"{time.strftime('%Y%m%d_%H%M%S')}_{_clean(family)}"
    path, seq = os.path.join(MINIGAME_ROOT, base), 0
    while os.path.exists(path):
        seq += 1
        path = os.path.join(MINIGAME_ROOT, f'{base}_{seq:02d}')
    os.makedirs(path)
    return path


def _folder_bytes(folder):
    total = 0
    for name in os.listdir(folder):
        try:
            total += os.path.getsize(os.path.join(folder, name))
        except OSError:
            pass
    return total


def prune_minigames(pause_s=0.0, spare=None):
    """Room for one more round: keep KEEP_MINIGAMES - 1 rounds, within MINIGAME_MAX_BYTES.

    ``pause_s``: a rest between the folders it measures (after a round,
    when something else may need the disk); ``spare``: the name of a round
    never to remove (the one just recorded).
    """
    if not os.path.isdir(MINIGAME_ROOT):
        return
    rounds = [n for n in os.listdir(MINIGAME_ROOT) if os.path.isdir(os.path.join(MINIGAME_ROOT, n))]
    rounds.sort(key=lambda n: (os.path.getctime(os.path.join(MINIGAME_ROOT, n)), n))   # oldest first
    sizes = {}
    for name in rounds:
        sizes[name] = _folder_bytes(os.path.join(MINIGAME_ROOT, name))
        if pause_s:
            time.sleep(pause_s)
    removable = [n for n in rounds if n != spare]
    while removable and (len(rounds) >= KEEP_MINIGAMES or sum(sizes[n] for n in rounds) > MINIGAME_MAX_BYTES):
        oldest = removable.pop(0)
        rounds.remove(oldest)
        shutil.rmtree(os.path.join(MINIGAME_ROOT, oldest), ignore_errors=True)


def archive_session_log(path):
    """Move the previous run's session log to logs/debug/sessions/<its last write time>_<nn>_session.log.

    Called before a new run opens ``path`` for writing, so a restart (or a
    crash loop) no longer erases what happened before it. The newest
    KEEP_SESSIONS are kept and served by the status server like debug shots.
    """
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return None
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    # Last write = when that run ended (creation time can be inherited on Windows: file tunnelling)
    ended = time.strftime('%Y%m%d_%H%M%S', time.localtime(os.path.getmtime(path)))
    seq = 0  # zero-padded so names sort in archive order within the same second
    target = os.path.join(SESSIONS_DIR, f'{ended}_{seq:02d}_session.log')
    while os.path.exists(target):
        seq += 1
        target = os.path.join(SESSIONS_DIR, f'{ended}_{seq:02d}_session.log')
    os.replace(path, target)
    _prune_sessions()
    return target


def _prune_sessions():
    names = sorted(n for n in os.listdir(SESSIONS_DIR) if n.endswith('.log'))
    for name in names[:-KEEP_SESSIONS]:
        try:
            os.remove(os.path.join(SESSIONS_DIR, name))
        except OSError:
            pass


def listing():
    """{'debug/<category>' | 'captcha/<session>' | 'minigame/<round>': [files]} for the status server."""
    out = {}
    for prefix, root in _served_roots().items():
        if not os.path.isdir(root):
            continue
        for sub in sorted(os.listdir(root)):
            folder = os.path.join(root, sub)
            if os.path.isdir(folder):
                out[f'{prefix}/{sub}'] = sorted(n for n in os.listdir(folder) if n.endswith(SERVED_SUFFIXES))
    return out


def resolve(rel_path):
    """Filesystem path for a served file ('debug/<cat>/<name>' or 'captcha/<session>/<name>'), or None."""
    parts = str(rel_path).replace('\\', '/').split('/')
    if len(parts) != 3 or parts[0] not in _served_roots():
        return None
    if any(p in ('', '.', '..') or _SAFE.search(p) for p in parts[1:]):
        return None
    if not parts[2].endswith(SERVED_SUFFIXES):
        return None
    path = os.path.join(_served_roots()[parts[0]], parts[1], parts[2])
    return path if os.path.isfile(path) else None
