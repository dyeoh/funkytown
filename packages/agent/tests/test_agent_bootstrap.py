"""A whole agent: started, stopped at every point of its start, and asked over a real socket."""

import json
import socket
import threading
from collections.abc import Callable
from contextlib import nullcontext
from operator import attrgetter
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from agent_rig import MadeAgent, bgra, command, own_threads, recording, screen, until
from conftest import TOKEN
from maple_agent import bootstrap
from maple_agent.bootstrap import AgentStartedError, AgentStoppedError
from maple_agent.runtime import InputRefusedError, Intent, Lane, StepContext, StopRequest
from maple_agent.sources import NewestPictures
from maple_contracts.api.v1 import BotCommand
from maple_core.timing import SYSTEM_CLOCK
from maple_input.keys import resolve
from maple_vision.capture.backend import ClientGeometry
from maple_vision.capture.backend import FakeBackend as FakeCapture
from structlog.testing import capture_logs


@pytest.fixture(autouse=True)
def nothing_left():
    """Whatever a test does, no thread of an agent outlives it."""
    yield
    until(lambda: own_threads() == [])


def test_building_an_agent_starts_nothing(tmp_path: Path):
    made = MadeAgent(tmp_path)
    assert own_threads() == []
    assert made.store.asked == 0
    assert made.agent.stop()  # stopping what never started is no error


def test_an_agent_on_a_recording_answers_over_a_socket(tmp_path: Path):
    made = MadeAgent(tmp_path)
    made.play(recording(tmp_path / "round"))
    (made.folder.debug / "shots").mkdir()
    (made.folder.debug / "shots" / "one.png").write_bytes(b"picture")
    made.folder.log_file.write_text("{}\n", encoding="utf-8")  # it names the token's fingerprint: not to be served
    made.start()
    try:
        assert made.context.api.address is not None
        with socket.create_connection(made.context.api.address, timeout=20.0) as stream:
            host, port = made.context.api.address
            head = f"GET /v1/events HTTP/1.1\r\nHost: {host}:{port}\r\nAuthorization: Bearer {TOKEN}\r\n\r\n"
            stream.sendall(head.encode())
            assert stream.recv(65536).startswith(b"HTTP/1.1 200")
            until(lambda: (made.status().get("player") or {}).get("x") == 9 + 125)
            status = made.status()
            assert (status["state"], status["capture"]["backend"], status["capture"]["ready"]) == (
                "idle",
                "replay",
                True,
            )
            assert status["input"]["backend"] == "none"
            assert status["version"]["package"] == "maple-agent"
            check_pages(made)
            code, body = made.ask("/v1/commands", command(BotCommand.STOP).model_dump(mode="json"))
            assert (code, json.loads(body)["accepted"]) == (200, True)
            assert made.context.stop.wait(20.0)
            assert made.agent.stop()
            told = b""
            while block := stream.recv(65536):
                told += block
        assert b"event: command_ended" in told  # the streams carry the last events
    finally:
        made.agent.stop()
    assert made.store.token == TOKEN


def check_pages(made: MadeAgent) -> None:
    code, picture = made.ask("/v1/screenshot")
    frame = cv2.imdecode(np.frombuffer(picture, np.uint8), cv2.IMREAD_COLOR)
    assert (code, frame.shape) == (200, (768, 1366, 3))  # type: ignore[union-attr]
    code, picture = made.ask("/v1/minimap")
    assert (code, picture[1:4]) == (200, b"PNG")
    code, listing = made.ask("/v1/debug/files")
    assert (code, json.loads(listing)["folders"]) == (200, {"debug/shots": ["one.png"]})
    code, metrics = made.ask("/v1/metrics")
    values = dict(line.split(" ") for line in metrics.decode().splitlines() if not line.startswith("#"))
    assert code == 200
    assert float(values["maple_input_refused_total"]) == 0
    assert float(values["maple_capture_sessions_total"]) == 1
    assert float(values["maple_bot_turn_p95_ms"]) >= 0


def test_without_a_game_there_is_a_status_and_no_picture(tmp_path: Path):
    made = MadeAgent(tmp_path)
    made.start()
    try:
        until(lambda: made.status().get("state") == "client_closed")
        assert made.ask("/v1/screenshot")[0] == 503
        assert made.ask("/v1/minimap")[0] == 503
    finally:
        assert made.agent.stop()


def test_the_port_is_free_again_after_a_stop(tmp_path: Path):
    made = MadeAgent(tmp_path)
    made.start()
    address = made.context.api.address
    assert address is not None
    assert made.agent.stop()
    assert made.agent.stop()
    with pytest.raises(OSError):  # noqa: PT011 (which one depends on the system)
        socket.create_connection(address, timeout=1.0)


def test_an_agent_that_was_stopped_does_not_start(tmp_path: Path):
    made = MadeAgent(tmp_path)
    made.agent.stop()
    with pytest.raises(AgentStoppedError):
        made.agent.start()
    assert own_threads() == []


def test_an_agent_that_runs_is_not_started_again_and_not_stopped_by_the_attempt(tmp_path: Path):
    made = MadeAgent(tmp_path)
    made.start()
    try:
        with pytest.raises(AgentStartedError):
            made.agent.start()
        until(lambda: made.status().get("state") == "client_closed")
        assert not made.context.stop.asked
    finally:
        assert made.agent.stop()


@pytest.mark.parametrize("part", ["capture", "bot", "watchers", "api"])
def test_a_start_that_fails_half_way_leaves_nothing_running(tmp_path: Path, part: str, monkeypatch: pytest.MonkeyPatch):
    made = MadeAgent(tmp_path)

    def fail() -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(getattr(made.context, part), "start", fail)
    with capture_logs() as logs, pytest.raises(RuntimeError, match="new thread"):
        made.agent.start()
    assert own_threads() == []
    assert [line["reason"] for line in logs if line["event"] == "agent.stopped"] == ["start_failed"]


@pytest.mark.parametrize("part", ["capture", "bot", "watchers", "api"])
def test_a_stop_during_the_start_ends_what_had_begun(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, part: str):
    made = MadeAgent(tmp_path)
    beginning = getattr(made.context, part)
    begin, stopped = beginning.start, []
    stopping = threading.Thread(target=lambda: stopped.append(made.agent.stop()))

    def start_while_another_thread_stops() -> None:
        begin()
        stopping.start()
        until(made.agent._stopping.is_set)

    monkeypatch.setattr(beginning, "start", start_while_another_thread_stops)
    with nullcontext() if part == "api" else pytest.raises(AgentStoppedError):
        made.agent.start()  # with the API begun the start is complete, and the stop has its turn after it
    stopping.join(20.0)
    assert stopped == [True]
    assert made.context.api.address is None
    assert own_threads() == []


STEPS = {
    "bot": ("bot", "stop"),
    "input": ("input.guard", "release_all"),
    "control": ("control", "close"),
    "watchers": ("watchers", "stop"),
    "api": ("api", "close"),
    "capture": ("capture", "stop"),
}


@pytest.mark.parametrize("step", list(STEPS))
def test_a_step_of_the_stop_that_fails_keeps_no_other_from_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str
):
    made = MadeAgent(tmp_path, watch_only=False)
    made.play(recording(tmp_path / "round"))
    made.start()
    until(lambda: made.status().get("state") == "idle")
    made.context.input.guard.hold(resolve("a"), send=False)  # something to let go
    path, method = STEPS[step]
    part = attrgetter(path)(made.context)
    real = getattr(part, method)

    def fail(*args: Any, **kwargs: Any) -> None:
        real(*args, **kwargs)
        raise OSError(5, "no more")

    if step == "input":  # the bot thread lets go at its own end, before this step comes
        monkeypatch.setattr(type(made.context.input), "disarm_and_let_go", fail_after(made, real))
    else:
        monkeypatch.setattr(part, method, fail)
    with capture_logs() as logs:
        assert made.agent.stop() is False
    assert made.agent.stop() is False
    assert own_threads() == []
    assert made.context.api.address is None
    assert [line["step"] for line in logs if line["event"] == "agent.stop_step_failed"] == [step]
    [ended] = [line for line in logs if line["event"] == "agent.stopped_badly"]
    assert ended["log_level"] == "warning"


def fail_after(made: MadeAgent, let_go: Callable[[], object]) -> Callable[[object], None]:
    def fail(_input: object) -> None:
        made.context.input.backend.disarm()
        let_go()
        raise OSError(5, "no more")

    return fail


def test_a_bot_thread_that_hangs_keeps_no_key_down_and_presses_none_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(bootstrap, "BOT_WITHIN_S", 0.1)
    holding, let_it_end = threading.Event(), threading.Event()
    refused: list[Exception] = []

    def stuck(_intent: Intent, _step: StepContext) -> None:
        guard = made.context.input.guard
        guard.down(resolve("left"))
        holding.set()
        let_it_end.wait(20.0)  # it ignores its token, as a step must not
        try:
            guard.down(resolve("right"))
        except InputRefusedError as exc:
            refused.append(exc)

    made = MadeAgent(tmp_path, {"stuck": stuck}, watch_only=False)
    made.start()
    try:
        made.context.lanes.submit(Intent("stuck", Lane.RECOVERY))
        assert holding.wait(20.0)
        with capture_logs() as logs:
            assert made.agent.stop() is False
        [ended] = [line for line in logs if line["event"] == "agent.stopped_badly"]
        assert (ended["bot_ended"], ended["input_let_go"], ended["capture_ended"]) == (False, True, True)
        assert own_threads() == ["bot"]
    finally:
        let_it_end.set()
    until(lambda: own_threads() == [])
    assert len(refused) == 1
    assert made.sent.sent() == [("key_down", "left"), ("key_up", "left")]


def test_a_capture_that_hangs_is_not_waited_for_beyond_the_deadline_and_is_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(bootstrap, "STOP_WITHIN_S", 2.0)
    made = MadeAgent(tmp_path)
    hanging, let_it_end = threading.Event(), threading.Event()

    def look_for_a_window() -> None:
        hanging.set()
        let_it_end.wait(20.0)

    made.source = look_for_a_window
    made.start()
    try:
        assert hanging.wait(20.0)
        with capture_logs() as logs:
            assert made.agent.stop() is False
        [ended] = [line for line in logs if line["event"] == "agent.stopped_badly"]
        assert (ended["bot_ended"], ended["api_ended"], ended["capture_ended"]) == (True, True, False)
    finally:
        let_it_end.set()


def test_after_the_game_is_opened_again_no_picture_of_the_old_one_is_served(tmp_path: Path):
    made = MadeAgent(tmp_path)
    context = made.context
    pictures = NewestPictures(context.newest, context.tracker, context.capture)
    first = FakeCapture(ClientGeometry(1366, 768))
    made.source = lambda: first
    context.capture.step()
    first.emit(bgra(screen()), SYSTEM_CLOCK.now())
    context.capture.step()
    assert pictures.screenshot() is not None
    assert pictures.minimap() is not None
    first.closed = True
    until(lambda: (context.capture.step(), context.capture.backend_name == "none")[1])
    assert (pictures.screenshot(), pictures.minimap()) == (None, None)
    second = FakeCapture(ClientGeometry(1366, 768))
    made.source = lambda: second
    context.capture.step()
    assert (context.capture.sessions, context.frames.latest() is None) == (2, False)  # the buffer keeps the old frame
    assert (pictures.screenshot(), pictures.minimap()) == (None, None)
    second.emit(bgra(screen()), SYSTEM_CLOCK.now())
    context.capture.step()
    assert pictures.screenshot() is not None


def test_the_first_reason_to_stop_is_kept_and_a_failure_is_never_forgotten():
    stop = StopRequest()
    assert (stop.reason, stop.wait(0), stop.asked) == ("", False, False)
    stop.ask("command")
    stop.ask("interrupted")
    assert (stop.reason, stop.wait(0), stop.failed) == ("command", True, False)
    stop.ask("bot_thread_failed", failed=True)
    assert (stop.reason, stop.failed) == ("command", True)
