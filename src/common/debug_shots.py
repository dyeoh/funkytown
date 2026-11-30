"""Debug screenshots: save the current frame when a UI step fails or stalls.

Files go to ``logs/debug/<category>/<timestamp>_<label>.png`` (the newest
KEEP per category are kept). The status server lists and serves them
read-only (``/debug`` and ``/debug/file?path=...``), together with the
captcha recordings in ``logs/captcha``, so a headless VM can be debugged
without RDP or shutting it down.
"""

import os
import re
import time

import cv2

from src.common import config

DEBUG_ROOT = os.path.join('logs', 'debug')
CAPTCHA_ROOT = os.path.join('logs', 'captcha')
KEEP = 60
SESSIONS_DIR = os.path.join(DEBUG_ROOT, 'sessions')
KEEP_SESSIONS = 10
SERVED_SUFFIXES = ('.png', '.jpg', '.json', '.npz', '.log')
_SAFE = re.compile(r'[^A-Za-z0-9_.-]+')


def _clean(text):
    return _SAFE.sub('_', str(text))[:60] or 'shot'


def save(category, label, frame=None):
    """Save ``frame`` (default: the current capture frame); returns the path, or None."""
    if frame is None:
        frame = config.capture.frame if config.capture is not None else None
    if frame is None:
        return None
    folder = os.path.join(DEBUG_ROOT, _clean(category))
    os.makedirs(folder, exist_ok=True)
    millis = int(time.time() * 1000) % 1000
    path = os.path.join(folder, f"{time.strftime('%Y%m%d_%H%M%S')}{millis:03d}_{_clean(label)}.png")
    cv2.imwrite(path, frame)
    _prune(folder)
    print(f'[Debug] saved {path}')
    return path


def _prune(folder):
    names = sorted(n for n in os.listdir(folder) if n.endswith('.png'))
    for name in names[:-KEEP]:
        try:
            os.remove(os.path.join(folder, name))
        except OSError:
            pass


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
    """{'debug/<category>': [files], 'captcha/<session>': [files]} for the status server."""
    out = {}
    for root, prefix in ((DEBUG_ROOT, 'debug'), (CAPTCHA_ROOT, 'captcha')):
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
    if len(parts) != 3 or parts[0] not in ('debug', 'captcha'):
        return None
    if any(p in ('', '.', '..') or _SAFE.search(p) for p in parts[1:]):
        return None
    if not parts[2].endswith(SERVED_SUFFIXES):
        return None
    root = DEBUG_ROOT if parts[0] == 'debug' else CAPTCHA_ROOT
    path = os.path.join(root, parts[1], parts[2])
    return path if os.path.isfile(path) else None
