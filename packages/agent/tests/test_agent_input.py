"""Watch-only: no input can be sent, whoever tries. And whose the input is when it can."""

import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from agent_rig import MadeAgent, command
from maple_agent.runtime import InputRefusedError, WatchOnlyBackend, open_agent_input
from maple_contracts.api.v1 import (
    BotCommand,
    CommandEnvelope,
    ConfigPatch,
    InputBackendName,
    InputSelfTestRequest,
    RejectReason,
)
from maple_core.timing import FakeClock
from maple_input.backend import FakeBackend, InputBackend
from maple_input.keys import resolve
from structlog.testing import capture_logs

LEFT = resolve("left")
CALLS: tuple[Callable[[InputBackend], object], ...] = (
    lambda backend: backend.key_down(LEFT),
    lambda backend: backend.key_up(LEFT),
    lambda backend: backend.move_to(1, 2),
    lambda backend: backend.button_down("left"),
    lambda backend: backend.button_up("left"),
    lambda backend: backend.cursor_position(),
)


def never_opened() -> InputBackend:
    raise AssertionError("a watch-only agent opened the real input")


def test_watch_only_refuses_every_call_loudly():
    backend = WatchOnlyBackend(FakeClock())
    with capture_logs() as logs:
        for call in CALLS * 3:
            with pytest.raises(InputRefusedError, match="only watches"):
                call(backend)
    assert backend.refused == 3 * len(CALLS)
    refusals = [line for line in logs if line["event"] == "input.refused"]
    assert len(refusals) == len(CALLS)  # one line for each kind of call, not one for each call
    assert {line["log_level"] for line in refusals} == {"error"}


def test_a_minute_later_the_refusals_are_logged_again_with_their_number():
    clock = FakeClock()
    backend = WatchOnlyBackend(clock)
    with capture_logs() as logs:
        for _ in range(5):
            with pytest.raises(InputRefusedError):
                backend.key_down(LEFT)
        clock.advance(61.0)
        with pytest.raises(InputRefusedError):
            backend.key_down(LEFT)
    assert [line["refused_count"] for line in logs] == [1, 5]


def test_watch_only_never_opens_the_real_backend_and_the_guard_holds_nothing():
    watching = open_agent_input(watch_only=True, open_backend=never_opened)
    watching.backend.claim()
    with pytest.raises(InputRefusedError):
        watching.guard.down(LEFT)
    with pytest.raises(InputRefusedError):
        watching.guard.hold(LEFT)
    assert (watching.guard.down_keys, watching.guard.holds) == (frozenset(), frozenset())
    assert watching.guard.release_all(sweep=True) == 0
    assert watching.refusals() == 2
    assert watching.info().backend is InputBackendName.NONE


def test_only_the_bot_thread_presses_and_anyone_may_let_go():
    sent = FakeBackend()
    own = open_agent_input(watch_only=False, open_backend=lambda: sent)
    presses, releases = (CALLS[0], CALLS[2], CALLS[3]), (CALLS[1], CALLS[4])
    for press in presses:
        with pytest.raises(InputRefusedError, match="only the bot thread"):
            press(own.backend)  # nobody has claimed it yet
    claiming = threading.Thread(target=own.backend.claim)
    claiming.start()
    claiming.join()
    for press in presses:
        with pytest.raises(InputRefusedError, match="only the bot thread"):
            press(own.backend)
    assert sent.events == []
    for release in releases:
        release(own.backend)
    assert [kind for kind, _ in sent.sent()] == ["key_up", "button_up"]
    own.backend.claim()
    for press in presses:
        press(own.backend)
    assert len(sent.events) == 5


def test_a_whole_agent_that_watches_has_no_real_input_and_no_command_gives_it_one(tmp_path: Path):
    made = MadeAgent(tmp_path)
    context = made.context
    assert made.real_input_opened == 0
    assert context.input.backend.name == "none"
    patch = ConfigPatch(changes={"watch_only": False})
    ack = context.control.submit(CommandEnvelope(command_id="c", idempotency_key="c", command=patch))
    assert ack.reason is RejectReason.UNSUPPORTED_KIND
    test = CommandEnvelope(command_id="t", idempotency_key="t", command=InputSelfTestRequest())
    assert context.control.submit(test).reason is RejectReason.UNSUPPORTED_KIND
    assert context.control.submit(command(BotCommand.START)).reason is RejectReason.REFUSED
    assert context.settings.watch_only
    assert made.real_input_opened == 0


def test_the_setting_opens_the_real_backend_once(tmp_path: Path):
    made = MadeAgent(tmp_path, watch_only=False)
    assert made.real_input_opened == 1
    assert made.context.input.info().backend is InputBackendName.RECORDING


def test_a_watch_only_agent_loads_neither_the_driver_nor_the_capture_library(tmp_path: Path):
    """In a process of its own, with the real way to the input in place and no game window to be found."""
    code = """
import sys
import threading
from pathlib import Path
import maple_agent.program
from maple_agent.bootstrap import Agent, Given, Outside, build_context
from maple_agent.folders import DataFolder
from maple_agent.settings import AgentSettings
from maple_core.logging import RingBufferHandler
from maple_core.secrets import SecretResolver
assert threading.active_count() == 1, "importing the program started a thread"
folder = DataFolder(Path(sys.argv[1]))
outside = Outside(open_capture=lambda _title: None, secrets=lambda _root: SecretResolver([]))
agent = Agent(build_context(Given(AgentSettings(), folder, RingBufferHandler()), outside))
agent.context.capture.start(); agent.context.bot.start()
assert agent.stop()
loaded = {"maple_input.driver", "interception", "windows_capture", "maple_vision.capture.wgc"} & set(sys.modules)
assert not loaded, loaded
"""
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0, done.stderr
