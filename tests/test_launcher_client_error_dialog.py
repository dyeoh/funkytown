"""LauncherScreen: the client's native error box is found, ignored as the game window, and closed."""

import subprocess

from src.login import launcher_screen as ls

CLIENT_PID = 4242
GAME, DIALOG = 100, 200
STATIC, BUTTON = 201, 202

CLASSES = {GAME: 'MapleStoryClass', DIALOG: '#32770', STATIC: 'Static', BUTTON: 'Button'}
TEXTS = {STATIC: 'The connection to the server has ended.\nPlease try it again later.', BUTTON: 'OK'}


def _patch(monkeypatch, top_windows, pid: int | None = CLIENT_PID):
    monkeypatch.setattr(ls, '_class_name', lambda h: CLASSES[h])
    monkeypatch.setattr(ls, '_window_text', lambda h: TEXTS.get(h, ''))
    monkeypatch.setattr(ls, '_child_windows', lambda h: [STATIC, BUTTON] if h == DIALOG else [])
    monkeypatch.setattr(ls.LauncherScreen, '_find_process_pid', staticmethod(lambda name: pid))
    monkeypatch.setattr(ls.LauncherScreen, '_find_top_windows', staticmethod(lambda p: top_windows))


def test_dialog_found_with_text(monkeypatch):
    _patch(monkeypatch, [GAME, DIALOG])
    dialog = ls.LauncherScreen().find_client_error_dialog()
    assert dialog is not None
    assert dialog.hwnd == DIALOG
    assert 'connection to the server has ended' in dialog.text


def test_no_dialog_when_only_game_window(monkeypatch):
    _patch(monkeypatch, [GAME])
    assert ls.LauncherScreen().find_client_error_dialog() is None


def test_no_dialog_when_client_not_running(monkeypatch):
    _patch(monkeypatch, [DIALOG], pid=None)
    assert ls.LauncherScreen().find_client_error_dialog() is None


def test_find_client_window_skips_dialogs(monkeypatch):
    monkeypatch.setattr(ls, '_class_name', lambda h: CLASSES[h])
    order = {0: DIALOG, DIALOG: GAME, GAME: 0}
    monkeypatch.setattr(ls.user32, 'FindWindowExW', lambda parent, after, cls, title: order[after or 0])
    assert ls.LauncherScreen().find_client_window() == GAME


def test_find_client_window_none_when_only_dialog(monkeypatch):
    monkeypatch.setattr(ls, '_class_name', lambda h: CLASSES[h])
    order = {0: DIALOG, DIALOG: 0}
    monkeypatch.setattr(ls.user32, 'FindWindowExW', lambda parent, after, cls, title: order[after or 0])
    assert ls.LauncherScreen().find_client_window() is None


def _close(monkeypatch, exits_after_click):
    posted, killed = [], []
    _patch(monkeypatch, [DIALOG])
    monkeypatch.setattr(ls.user32, 'PostMessageW', lambda h, msg, wparam, lparam: posted.append((h, msg)))
    monkeypatch.setattr(subprocess, 'run', lambda args, **kw: killed.append(args))
    waits = iter([exits_after_click, True])
    monkeypatch.setattr(ls.LauncherScreen, '_wait_client_exit', lambda self, t: next(waits))
    dialog = ls.ClientErrorDialog(hwnd=DIALOG, text='x')
    return ls.LauncherScreen().close_client_error_dialog(dialog), posted, killed


def test_close_clicks_ok_without_kill(monkeypatch):
    ok, posted, killed = _close(monkeypatch, exits_after_click=True)
    assert ok
    assert posted == [(BUTTON, ls.BM_CLICK)]
    assert killed == []


def test_close_kills_lingering_client(monkeypatch):
    ok, _, killed = _close(monkeypatch, exits_after_click=False)
    assert ok
    assert killed == [['taskkill', '/IM', ls.CLIENT_PROCESS_NAME, '/F']]
