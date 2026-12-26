"""A whole agent on a made recording in which a rune and a Lie Detector's panel appear."""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from agent_rig import MadeAgent, command, own_threads, screen, until
from conftest import TOKEN
from maple_agent.folders import installation
from maple_agent.runtime import IntentLanes
from maple_agent.watch import Kit, View, Watchers, watcher_plans
from maple_agent.watch.watchers import WatchersError
from maple_contracts.api.v1 import Alert, AlertSeverity, BotCommand
from maple_core.errors import AbortedError
from maple_core.timing import AbortToken
from maple_devtools.bench import budget_limit
from maple_vision.capture.replay import INDEX, FrameFolderWriter
from maple_vision.capture.stats import P95, percentile
from maple_vision.frames import Frame, Image
from structlog.testing import capture_logs
from watch_scenes import with_panel, with_rune

FRAME_S = 0.1
PLAIN, WITH_RUNE, WITH_BOTH = 10, 20, 400  # frames of each: a second, two, and then until the test ends


@pytest.fixture(autouse=True)
def nothing_left() -> Iterator[None]:
    """Whatever a test does, no thread of an agent outlives it."""
    yield
    until(lambda: own_threads() == [])


def scenes() -> tuple[Image, Image, Image]:
    return screen(), with_rune(), with_panel(with_rune())


def round_with_a_rune_and_a_panel(folder: Path) -> Path:
    with FrameFolderWriter(folder) as writer:
        for number, image in enumerate(scenes(), start=1):
            writer.add(Frame(image, number, number * FRAME_S))
    index = folder / INDEX
    lines = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines()]
    shown = [line for line, count in zip(lines, (PLAIN, WITH_RUNE, WITH_BOTH), strict=True) for _ in range(count)]
    played = (line | {"seq": seq, "captured_at": seq * FRAME_S} for seq, line in enumerate(shown, start=1))
    index.write_text("".join(json.dumps(line) + "\n" for line in played), encoding="utf-8")
    return folder


class Notes:
    """A tracker that writes down which picture each published frame was."""

    def __init__(self) -> None:
        self._pictures = dict(zip(("plain", "rune", "both"), scenes(), strict=True))
        self.kept: dict[int, str] = {}

    def on_frame(self, frame: Frame, _session: int) -> None:
        self.kept[frame.seq] = next(
            name for name, image in self._pictures.items() if np.array_equal(image, frame.image)
        )

    def on_idle(self, *, capturing: bool) -> None:
        pass


class Stream:
    """The agent's event stream over a socket, read on a thread of its own until the agent ends it."""

    def __init__(self, address: tuple[str, int]) -> None:
        self._socket = socket.create_connection(address, timeout=20.0)
        head = f"GET /v1/events HTTP/1.1\r\nHost: {address[0]}:{address[1]}\r\nAuthorization: Bearer {TOKEN}\r\n\r\n"
        self._socket.sendall(head.encode())
        self._blocks: list[bytes] = []  # only added to: a reader joins what is there
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        with self._socket:
            while block := self._socket.recv(65536):
                self._blocks.append(block)

    @property
    def open(self) -> bool:
        return b"".join(self._blocks).startswith(b"HTTP/1.1 200")

    def join(self) -> None:
        """After the agent's stop: everything has been read."""
        self._thread.join(20.0)
        assert not self._thread.is_alive()

    def told(self, kind: str) -> list[dict[str, Any]]:
        whole = b"".join(self._blocks).rpartition(b"\n")[0].decode()  # what comes after the last line end is cut short
        lines = [line for line in whole.split("\n") if line.startswith("data: ")]
        events = [json.loads(line.removeprefix("data: "))["event"] for line in lines]
        return [event for event in events if event["type"] == kind]


def test_a_rune_and_a_panel_come_out_as_events_with_their_frames_and_nothing_is_pressed(tmp_path: Path):
    made = MadeAgent(tmp_path)
    notes = Notes()
    made.context.capture._trackers = (*made.context.capture._trackers, notes)
    with capture_logs() as logs:
        made.start()
        try:
            assert made.context.api.address is not None
            stream = Stream(made.context.api.address)
            until(lambda: stream.open)
            until(lambda: any(line["event"] == "watch.started" for line in logs))  # before the recording begins
            assert all(facts.on for facts in made.context.watchers.facts)
            made.play(round_with_a_rune_and_a_panel(tmp_path / "round"))
            until(lambda: bool(stream.told("lie_detector_detected")) and bool(stream.told("rune_detected")))
            status = made.status()
            _, metrics = made.ask("/v1/metrics")
        finally:
            assert made.agent.stop()
    stream.join()
    turns_ms = made.context.bot.times._times  # the thread that wrote them has ended
    assert len(turns_ms) > 50
    [rune], [panel] = stream.told("rune_detected"), stream.told("lie_detector_detected")
    assert (notes.kept[rune["frame_seq"]], notes.kept[panel["frame_seq"]]) == ("rune", "both")
    assert panel["variant"] == "captcha"
    assert stream.told("alert") == []
    seen = {line["what"]: line for line in logs if line["event"] == "watch.seen"}
    assert {what: line["frame_seq"] for what, line in seen.items()} == {
        "rune": rune["frame_seq"],
        "captcha": panel["frame_seq"],
    }
    assert percentile(turns_ms, P95) <= budget_limit("agent.watch_loop_turn")
    assert status["state"] == "idle"
    assert status["watchers_off"] == []
    assert 0 <= status["watchers_idle_s"] < 5
    assert b'maple_watcher_on{watcher="rune"} 1.0' in metrics
    assert b'maple_watcher_idle_s{watcher="text_panel"}' in metrics
    assert b"maple_input_refused_total 0.0" in metrics
    assert (made.sent.sent(), made.real_input_opened) == ([], 0)


def test_a_watcher_that_is_switched_off_does_not_look(tmp_path: Path):
    made = MadeAgent(tmp_path, watchers={"rune": False, "lost_game": False})
    names = [facts.name for facts in made.context.watchers.facts]
    assert "rune" not in names
    assert "lost_game" not in names
    assert "text_panel" in names


def test_the_watchers_look_without_a_game_window_too_and_a_box_of_the_client_is_an_alert(tmp_path: Path):
    class Desktop:
        shows = False

        def process_id(self, name: str) -> int | None:
            return 4242 if self.shows else None

        def top_windows(self, process_id: int) -> list[int]:
            return [200]

        def children(self, hwnd: int) -> list[int]:
            return [201]

        def class_name(self, hwnd: int) -> str:
            return "#32770" if hwnd == 200 else "Static"

        def text(self, hwnd: int) -> str:
            return "The connection to the server has ended."

    made = MadeAgent(tmp_path)
    made.desktop = Desktop()
    with capture_logs() as logs:
        made.start()
        try:
            assert made.context.api.address is not None
            stream = Stream(made.context.api.address)
            until(lambda: stream.open)
            made.desktop.shows = True
            until(lambda: bool(stream.told("alert")))
        finally:
            assert made.agent.stop()
    stream.join()
    [alert] = stream.told("alert")
    assert (alert["code"], alert["severity"], alert["frame_seq"]) == ("client_error", "warning", None)
    [line] = [line for line in logs if line["event"] == "watch.seen"]
    assert (line["what"], line["frame_seq"], line["text"]) == (
        "client_error",
        None,
        "The connection to the server has ended.",
    )


def test_a_look_that_hangs_holds_up_neither_the_bot_thread_nor_the_rest_of_the_stop(tmp_path: Path):
    made = MadeAgent(tmp_path)
    hanging, let_it_end = threading.Event(), threading.Event()

    class Desktop:
        """The look of ``lost_game`` hangs in its first question."""

        def process_id(self, name: str) -> int | None:
            hanging.set()
            let_it_end.wait(20.0)
            return None

    made.desktop = Desktop()  # type: ignore[assignment]
    made.start()
    try:
        assert hanging.wait(20.0)
        ran: list[int] = []
        made.context.bot.times.add = lambda _seconds: ran.append(1)  # type: ignore[method-assign]
        until(lambda: len(ran) > 20)  # the bot thread turns on
        code, _ = made.ask("/v1/commands", command(BotCommand.PAUSE).model_dump(mode="json"))
        assert code == 200
        until(lambda: made.status().get("state") == "paused")  # and does what it is asked
        assert not let_it_end.is_set()
        with capture_logs() as logs:
            assert made.agent.stop() is False
        [ended] = [line for line in logs if line["event"] == "agent.stopped_badly"]
        assert (ended["bot_ended"], ended["watchers_ended"], ended["capture_ended"]) == (True, False, True)
    finally:
        let_it_end.set()


def test_a_pass_that_fails_does_not_end_the_watchers(tmp_path: Path):
    made = MadeAgent(tmp_path)
    failed: list[int] = []

    def fail(_view: View) -> None:
        failed.append(1)
        raise RuntimeError("no")

    made.context.watchers.run_pass = fail  # type: ignore[method-assign]
    with capture_logs() as logs:
        made.start()
        try:
            until(lambda: len(failed) >= 3)
        finally:
            assert made.agent.stop()
    assert sum(line["event"] == "watch.pass_failed" for line in logs) == 1


# --- the thread itself -------------------------------------------------------------------------


def test_a_watcher_thread_that_dies_is_told_at_once_and_the_agent_goes_on(tmp_path: Path):
    made = MadeAgent(tmp_path)

    def die() -> None:
        raise RuntimeError("outside of every pass")

    made.context.watchers.load = die  # type: ignore[method-assign]
    alerts = made.context.bus.subscribe_queue(Alert)
    with capture_logs() as logs:
        made.start()
        try:
            alert = alerts.get(20.0)
            until(lambda: len(made.status().get("watchers_off", ())) == len(watcher_plans()))
            _, metrics = made.ask("/v1/metrics")
            assert not made.context.stop.asked
        finally:
            assert made.agent.stop()
    assert (alert.code, alert.severity) == ("watchers_failed", AlertSeverity.CRITICAL)
    assert alerts.drain() == []  # once
    assert b'maple_watcher_on{watcher="death"} 0.0' in metrics
    assert "watch.nobody_looks" in [line["event"] for line in logs]


def bare_watchers(*, watching: bool = True) -> Watchers:
    """Watchers that see nothing, for their thread's sake."""

    class NoViews:
        def next(self, abort: AbortToken) -> View:
            abort.wait(20.0)
            raise AbortedError(abort.reason)

    plans = watcher_plans() if watching else ()
    return Watchers(plans, Kit(installation() / "assets"), NoViews(), IntentLanes(), lambda _name: 0)  # type: ignore[arg-type]


def test_the_watchers_start_once_and_not_after_a_stop():
    watchers = bare_watchers()
    watchers.start()
    with pytest.raises(WatchersError, match="started"):
        watchers.start()
    assert watchers.stop(20.0)
    assert watchers.stop(-1.0)
    with pytest.raises(WatchersError):
        watchers.start()
    stopped = bare_watchers()
    assert stopped.stop(0.0)
    with pytest.raises(WatchersError, match="stopped"):
        stopped.start()
    assert own_threads() == []


def test_a_stop_while_they_start_leaves_no_thread(monkeypatch: pytest.MonkeyPatch):
    watchers = bare_watchers()
    begin, ended = watchers._thread.start, []
    stopping = threading.Thread(target=lambda: ended.append(watchers.stop(20.0)))

    def start() -> None:
        stopping.start()
        until(lambda: watchers._abort.fired)  # the stop has come, and waits for its turn
        begin()

    monkeypatch.setattr(watchers._thread, "start", start)
    watchers.start()
    stopping.join(20.0)
    assert ended == [True]
    assert own_threads() == []


def test_with_every_watcher_switched_off_there_is_no_thread():
    watchers = bare_watchers(watching=False)
    watchers.start()
    assert own_threads() == []
    assert (watchers.off, watchers.idle_s()) == ((), None)
    assert watchers.stop(0.0)


def test_nobody_can_take_the_watchers_answers_over_without_their_book(tmp_path: Path):
    with pytest.raises(ValueError, match="rune"):
        MadeAgent(tmp_path, {"rune": lambda _intent, _step: None})
