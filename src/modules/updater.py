"""
Git-Pull Content Updater
=========================

Deterministic update mechanism for VM deployments. Periodically fast-forwards
the local checkout from its git upstream:

  - Content-only updates (resources/*: routines, command books, keybindings,
    layouts) are hot-reloaded by asking the bot thread to reload at its next
    loop boundary — safe mid-farm.
  - Code updates (src/, assets/, main.py, ...) write a `.update_pending`
    marker and wait for a manual restart, unless 'updater.auto_restart' is
    enabled, in which case the process restarts itself at the next
    IDLE/LOGIN moment.

Enable with local settings key 'updater.enabled' or env FUNKYTOWN_UPDATER=1.
There is no LLM or remote-control involvement — every step is a git command
with one correct outcome.
"""

import os
import subprocess
import sys
import threading
import time

from src.common import config
from src.common.bot_state import BotState
from src.common.local_settings import local_settings

_PROJECT_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
UPDATE_PENDING_MARKER = os.path.join(_PROJECT_ROOT, '.update_pending')

GIT_TIMEOUT = 60
DEFAULT_INTERVAL_SEC = 300

# Changes confined to these top-level paths are hot-reloadable; anything
# else requires a process restart (templates are loaded at import time).
CONTENT_PATHS = ('resources/',)


def _git(*args):
    """Run a git command in the project root. Returns (returncode, stdout)."""
    result = subprocess.run(
        ['git', *args],
        cwd=_PROJECT_ROOT, capture_output=True, text=True,
        timeout=GIT_TIMEOUT,
    )
    return result.returncode, result.stdout.strip()


class Updater:
    """Daemon thread that pulls content updates from git."""

    def __init__(self):
        self._thread = None
        self._restart_pending = False

    def start(self):
        """Start the updater thread if enabled. Returns False when disabled."""
        enabled = (local_settings.get('updater.enabled', False)
                   or os.environ.get('FUNKYTOWN_UPDATER') == '1')
        if not enabled:
            return False
        self._thread = threading.Thread(target=self._main, daemon=True)
        self._thread.start()
        interval = local_settings.get('updater.interval_sec', DEFAULT_INTERVAL_SEC)
        print(f'[Updater] Git-pull updater started (every {interval}s)')
        return True

    def _main(self):
        interval = local_settings.get('updater.interval_sec', DEFAULT_INTERVAL_SEC)
        while True:
            time.sleep(interval)
            try:
                self._check_once()
            except subprocess.TimeoutExpired:
                print('[Updater] Git command timed out — skipping cycle')
            except Exception as e:
                print(f'[Updater] Update check failed: {e}')

    def _check_once(self):
        """Fetch upstream and apply an update if one is available."""
        if self._restart_pending:
            self._try_restart()
            return

        code, dirty = _git('status', '--porcelain')
        if code != 0:
            print('[Updater] git status failed — skipping cycle')
            return
        if dirty:
            print('[Updater] Working tree is dirty — skipping update')
            return

        code, _ = _git('fetch', 'origin')
        if code != 0:
            print('[Updater] git fetch failed (offline?) — skipping cycle')
            return

        _, local_sha = _git('rev-parse', 'HEAD')
        code, upstream_sha = _git('rev-parse', '@{u}')
        if code != 0:
            print('[Updater] No upstream configured for this branch — skipping')
            return
        if local_sha == upstream_sha:
            return

        code, _ = _git('merge', '--ff-only', '@{u}')
        if code != 0:
            print('[Updater] Cannot fast-forward (branches diverged) — '
                  'manual intervention needed')
            return

        _, changed = _git('diff', '--name-only', f'{local_sha}..HEAD')
        changed_files = [f for f in changed.splitlines() if f]
        print(f'[Updater] Updated {local_sha[:8]} -> {upstream_sha[:8]} '
              f'({len(changed_files)} files)')
        self._apply(changed_files)

    def _apply(self, changed_files):
        """Hot-reload content changes; flag code changes for restart."""
        content_only = all(
            f.startswith(CONTENT_PATHS) for f in changed_files
        ) if changed_files else True

        if content_only:
            print('[Updater] Content-only update — requesting hot reload')
            config.bot.request_reload()
            return

        print('[Updater] Code changed — restart required to apply')
        with open(UPDATE_PENDING_MARKER, 'w', encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S\n'))
        self._restart_pending = True
        self._try_restart()

    def _try_restart(self):
        """Restart the process at a safe moment if auto_restart is enabled."""
        if not local_settings.get('updater.auto_restart', False):
            print('[Updater] Restart pending — auto_restart disabled, '
                  'restart manually to apply the update')
            return
        state = config.state_manager.state
        if state not in (BotState.IDLE, BotState.CLIENT_CLOSED):
            print(f'[Updater] Restart pending — waiting for IDLE/CLIENT_CLOSED '
                  f'(currently {state.value})')
            return

        print('[Updater] Restarting to apply update...')
        try:
            os.remove(UPDATE_PENDING_MARKER)
        except OSError:
            pass
        subprocess.Popen([sys.executable, 'main.py'], cwd=_PROJECT_ROOT)
        os._exit(0)


updater = Updater()
