"""A whole agent: started, stopped at every point of its start, and asked over a real socket."""

import json
import socket
import threading
from pathlib import Path

import cv2
import numpy as np
import pytest
from agent_rig import MadeAgent, command, own_threads, recording, until
from conftest import TOKEN
from maple_agent import bootstrap
from maple_agent.bootstrap import AgentStoppedError
from maple_agent.runtime import Intent, Lane, StopRequest
from maple_contracts.api.v1 import BotCommand
from maple_core.timing import AbortToken
from maple_input.keys import resolve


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
    assert (code, b"maple_bot_turn_p95_ms" in metrics, b"maple_input_refused_total 0" in metrics) == (200, True, True)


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


@pytest.mark.parametrize("part", ["capture", "bot", "api"])
def test_a_start_that_fails_half_way_leaves_nothing_running(tmp_path: Path, part: str, monkeypatch: pytest.MonkeyPatch):
    made = MadeAgent(tmp_path)

    def fail() -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(getattr(made.context, part), "start", fail)
    with pytest.raises(RuntimeError, match="new thread"):
        made.agent.start()
    assert own_threads() == []


def test_a_stop_during_the_start_ends_what_had_begun(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    made = MadeAgent(tmp_path)
    start_bot, stopped = made.context.bot.start, []
    stopping = threading.Thread(target=lambda: stopped.append(made.agent.stop()))

    def start_while_another_thread_stops() -> None:
        start_bot()
        stopping.start()
        until(made.agent._stopping.is_set)

    monkeypatch.setattr(made.context.bot, "start", start_while_another_thread_stops)
    with pytest.raises(AgentStoppedError):
        made.agent.start()
    stopping.join(20.0)
    assert stopped == [True]
    assert made.context.api.address is None
    assert own_threads() == []


def test_a_bot_thread_that_hangs_does_not_keep_a_key_down(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(bootstrap, "BOT_WITHIN_S", 0.1)
    made = MadeAgent(tmp_path, watch_only=False)
    holding, let_it_end = threading.Event(), threading.Event()

    def stuck(_intent: Intent, _abort: AbortToken) -> None:
        made.context.input.guard.down(resolve("left"))
        holding.set()
        let_it_end.wait(20.0)  # it ignores its token, as a step must not

    acts: dict[str, object] = made.context.bot._parts.acts  # type: ignore[assignment]
    acts["stuck"] = stuck
    made.start()
    try:
        made.context.lanes.submit(Intent("stuck", Lane.RECOVERY))
        assert holding.wait(20.0)
        assert made.agent.stop() is False
        assert made.sent.sent() == [("key_down", "left"), ("key_up", "left")]
        assert own_threads() == ["bot"]
    finally:
        let_it_end.set()


def test_the_first_reason_to_stop_is_kept():
    stop = StopRequest()
    assert (stop.reason, stop.wait(0)) == ("", False)
    stop.ask("command")
    stop.ask("interrupted")
    assert (stop.reason, stop.wait(0)) == ("command", True)
