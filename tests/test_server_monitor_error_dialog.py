"""ServerMonitor: a client error box closes the client and queues a relaunch."""

from src.common.bot_state import BotState
from src.login.launcher_screen import ClientErrorDialog
from src.modules import server_monitor as sm


class _States:
    def __init__(self):
        self.state = BotState.IDLE

    def set_state(self, state):
        self.state = state


def _setup(monkeypatch, dialog):
    closed = []
    states = _States()
    monkeypatch.setattr(sm.config, 'state_manager', states, raising=False)
    monkeypatch.setattr(sm.launcher_screen, 'find_client_error_dialog', lambda: dialog)
    monkeypatch.setattr(sm.launcher_screen, 'close_client_error_dialog', lambda d: closed.append(d) or True)
    monitor = sm.ServerMonitor()
    monitor._last_state_online = True
    monitor._client_launched_by_us = True
    return monitor, states, closed


def test_dialog_closes_client_and_queues_relaunch(monkeypatch):
    dialog = ClientErrorDialog(hwnd=7, text='The connection to the server has ended.')
    monitor, states, closed = _setup(monkeypatch, dialog)
    assert monitor._handle_client_error_dialog()
    assert closed == [dialog]
    assert states.state is BotState.CLIENT_CLOSED
    assert monitor._last_state_online is None
    assert not monitor._client_launched_by_us


def test_same_dialog_handled_once(monkeypatch):
    monitor, _, closed = _setup(monkeypatch, ClientErrorDialog(hwnd=7, text='x'))
    assert monitor._handle_client_error_dialog()
    assert not monitor._handle_client_error_dialog()
    assert len(closed) == 1


def test_no_dialog_no_action(monkeypatch):
    monitor, states, closed = _setup(monkeypatch, None)
    assert not monitor._handle_client_error_dialog()
    assert closed == []
    assert states.state is BotState.IDLE
