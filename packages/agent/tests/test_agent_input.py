"""Watch-only: no input can be sent, whoever tries. And whose the input is when it can."""

import subprocess
import sys
import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

import pytest
from agent_rig import MadeAgent, command
from maple_agent.runtime import InputRefusedError, open_agent_input
from maple_agent.runtime.inputs import Refusals, WatchOnlyBackend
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
from maple_input.keys import Key, resolve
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
    refusals = Refusals(FakeClock())
    backend = WatchOnlyBackend(refusals)
    with capture_logs() as logs:
        for call in CALLS * 3:
            with pytest.raises(InputRefusedError, match="only watches"):
                call(backend)
    assert refusals.count == 3 * len(CALLS)
    lines = [line for line in logs if line["event"] == "input.refused"]
    assert len(lines) == len(CALLS)  # one line for each kind of call, not one for each call
    assert {line["log_level"] for line in lines} == {"error"}


def test_a_minute_later_the_refusals_are_logged_again_with_their_number():
    clock = FakeClock()
    backend = WatchOnlyBackend(Refusals(clock))
    with capture_logs() as logs:
        for _ in range(5):
            with pytest.raises(InputRefusedError):
                backend.key_down(LEFT)
        clock.advance(61.0)
        with pytest.raises(InputRefusedError):
            backend.key_down(LEFT)
    assert [line["refused_count"] for line in logs] == [1, 5]


def test_no_refusal_is_lost_when_many_threads_try():
    refusals = Refusals()
    backend = WatchOnlyBackend(refusals)

    def try_often() -> None:
        for _ in range(500):
            with suppress(InputRefusedError):
                backend.key_down(LEFT)

    threads = [threading.Thread(target=try_often) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20.0)
    assert refusals.count == 2000


def test_watch_only_never_opens_the_real_backend_and_the_guard_holds_nothing():
    watching = open_agent_input(watch_only=True, open_backend=never_opened)
    watching.backend.claim()
    with pytest.raises(InputRefusedError):
        watching.guard.down(LEFT)
    with pytest.raises(InputRefusedError):
        watching.guard.hold(LEFT)
    assert (watching.guard.down_keys, watching.guard.holds) == (frozenset(), frozenset())
    assert watching.guard.release_all(sweep=True) == 0
    assert watching.refusals.count == 2
    assert watching.info().backend is InputBackendName.NONE


def on_a_thread(call: Callable[[], object]) -> None:
    thread = threading.Thread(target=call)
    thread.start()
    thread.join(20.0)


def test_only_the_bot_thread_uses_it_and_anyone_may_let_go():
    sent = FakeBackend()
    own = open_agent_input(watch_only=False, open_backend=lambda: sent)
    uses, releases = (CALLS[0], CALLS[2], CALLS[3], CALLS[5]), (CALLS[1], CALLS[4])
    for use in uses:
        with pytest.raises(InputRefusedError, match="only the bot thread"):
            use(own.backend)  # nobody has claimed it yet
    on_a_thread(own.backend.claim)
    for use in uses:
        with pytest.raises(InputRefusedError, match="only the bot thread"):
            use(own.backend)
    assert sent.events == []
    assert own.refusals.count == 8
    for release in releases:
        release(own.backend)
    assert [kind for kind, _ in sent.sent()] == ["key_up", "button_up"]


def test_it_is_claimed_once_and_the_first_owner_keeps_it():
    sent = FakeBackend()
    own = open_agent_input(watch_only=False, open_backend=lambda: sent)
    own.backend.claim()
    refused: list[Exception] = []

    def claim_too() -> None:
        try:
            own.backend.claim()
        except InputRefusedError as exc:
            refused.append(exc)

    on_a_thread(claim_too)
    claim_too()
    assert len(refused) == 2
    own.guard.down(LEFT)
    assert sent.sent() == [("key_down", "left")]


def test_once_disarmed_nothing_goes_down_and_everything_goes_up():
    sent = FakeBackend()
    own = open_agent_input(watch_only=False, open_backend=lambda: sent)
    own.backend.claim()
    own.guard.down(LEFT)
    own.disarm_and_let_go()
    for use in (CALLS[0], CALLS[2], CALLS[3], CALLS[5]):
        with pytest.raises(InputRefusedError, match="stopping"):
            use(own.backend)
    with pytest.raises(InputRefusedError):
        own.backend.claim()
    assert sent.sent() == [("key_down", "left"), ("key_up", "left")]


def test_a_driver_that_hangs_does_not_hang_the_disarming():
    going_on, sending = threading.Event(), threading.Event()

    class Hanging(FakeBackend):
        def key_down(self, key: Key) -> None:
            sending.set()
            going_on.wait(20.0)
            super().key_down(key)

    sent = Hanging()
    own = open_agent_input(watch_only=False, open_backend=lambda: sent)

    def bot() -> None:
        own.backend.claim()
        own.guard.down(LEFT)

    thread = threading.Thread(target=bot)
    thread.start()
    assert sending.wait(20.0)
    own.disarm_and_let_go()
    going_on.set()
    thread.join(20.0)
    assert sent.sent()[-1] == ("key_up", "left")  # the key that went down late is let up at once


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
    """In a process of its own, with the program's real ways to the input and to the capture.

    On Windows it really looks for a window, under a title that none has, so the capture's module is
    loaded and its library is not: that comes with the first window. Elsewhere the way to the capture
    ends before any window is looked for, so there this shows only that nothing Windows-only is loaded.
    """
    code = """
import sys
import threading
from pathlib import Path
from uuid import uuid4
import maple_agent.program
from maple_agent.bootstrap import Agent, Given, Outside, build_context
from maple_agent.folders import DataFolder
from maple_agent.settings import AgentSettings, CaptureSection
from maple_core.logging import RingBufferHandler
from maple_core.secrets import SecretResolver
assert threading.active_count() == 1, "importing the program started a thread"
assert "maple_vision.capture.wgc" not in sys.modules, "importing the program loaded the capture"
settings = AgentSettings(capture=CaptureSection(window_title=f"no window {uuid4()}"))
context = build_context(
    Given(settings, DataFolder(Path(sys.argv[1])), RingBufferHandler()),
    Outside(secrets=lambda _root: SecretResolver([])),
)
context.capture.step()
context.bot.turn()
assert context.control.snapshot().state.value == "client_closed"
assert ("maple_vision.capture.wgc" in sys.modules) == (sys.platform == "win32")
assert Agent(context).stop()
loaded = {"maple_input.driver", "interception", "windows_capture"} & set(sys.modules)
assert not loaded, loaded
"""
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0, done.stderr
