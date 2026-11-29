"""ServerMonitor: a patcher that hangs after PLAY is ended so the client relaunches."""

import subprocess

from src.modules import server_monitor as sm


def _monitor(clicked_ago=None):
    monitor = sm.ServerMonitor()
    if clicked_ago is not None:
        monitor._play_clicked = True
        monitor._play_clicked_at = sm.time.time() - clicked_ago
    return monitor


def test_not_stalled_before_play():
    assert not _monitor()._patcher_stalled()


def test_not_stalled_within_grace():
    assert not _monitor(clicked_ago=sm.ServerMonitor.PATCH_STALL_AFTER_PLAY_SEC - 5)._patcher_stalled()


def test_stalled_after_grace():
    assert _monitor(clicked_ago=sm.ServerMonitor.PATCH_STALL_AFTER_PLAY_SEC + 5)._patcher_stalled()


def test_kill_ends_patcher_once(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, 'run', lambda args, **kw: calls.append(args))
    monitor = _monitor(clicked_ago=sm.ServerMonitor.PATCH_STALL_AFTER_PLAY_SEC + 5)
    monitor._kill_stalled_patcher()
    assert calls == [['taskkill', '/IM', sm.PATCHER_PROCESS_NAME, '/F']]
    assert not monitor._patcher_stalled()


def test_kill_survives_taskkill_timeout(monkeypatch):
    def boom(args, **kw):
        raise subprocess.TimeoutExpired(args, kw['timeout'])
    monkeypatch.setattr(subprocess, 'run', boom)
    monitor = _monitor(clicked_ago=sm.ServerMonitor.PATCH_STALL_AFTER_PLAY_SEC + 5)
    monitor._kill_stalled_patcher()
    assert not monitor._patcher_stalled()
