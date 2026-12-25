"""The bot loop a turn at a time: what it sees, what it tells, and the commands it takes."""

import threading

import pytest
from agent_rig import NOW, LoopRig, bgra, command, screen, until
from maple_agent.runtime import Intent, Lane, LoopSettings, Trigger
from maple_agent.runtime.turns import SAMPLES, TurnTimes
from maple_contracts.api.v1 import (
    BotCommand,
    BotState,
    CaptureBackendName,
    CommandState,
    PlayerMoved,
    RejectReason,
    StateChanged,
)
from maple_contracts.common import ClientBox, ClientPoint
from maple_core.errors import WaitTimeoutError
from maple_core.timing import FakeClock
from maple_input.keys import resolve
from maple_vision.capture.backend import ClientGeometry
from maple_vision.minimap.calibration import GamePhase
from structlog.testing import capture_logs


def in_game() -> LoopRig:
    rig = LoopRig()
    rig.open_window()
    rig.show()
    rig.loop.turn()
    assert rig.fsm.state is BotState.IDLE
    return rig


def test_without_a_game_window_the_agent_waits_and_says_so():
    rig = LoopRig()
    rig.loop.turn()
    snapshot = rig.surface.snapshot()
    assert snapshot is not None
    assert (snapshot.state, snapshot.window, snapshot.player) == (BotState.CLIENT_CLOSED, None, None)
    assert snapshot.capture.backend is CaptureBackendName.NONE


def test_a_window_and_then_a_player_move_the_state_on():
    rig = LoopRig()
    rig.open_window()
    rig.loop.turn()
    assert rig.fsm.state is BotState.CLIENT_LAUNCHED
    rig.show(marker=None)
    rig.loop.turn()
    assert rig.fsm.state is BotState.CLIENT_LAUNCHED  # a minimap alone is no character
    rig.show(marker=(120, 40))
    rig.loop.turn()
    snapshot = rig.surface.snapshot()
    assert snapshot is not None
    assert (snapshot.state, snapshot.state_since) == (BotState.IDLE, NOW)
    assert snapshot.window == ClientBox(x1=0, y1=0, x2=1366, y2=768)
    assert snapshot.player == ClientPoint(x=9 + 125, y=70 + 45)  # the marker's centre, in client-area pixels
    assert (snapshot.capture.ready, snapshot.capture.client_size) == (True, (1366, 768))
    changes = [(event.previous.value, event.current.value, event.trigger) for event in rig.told(StateChanged)]
    assert changes == [
        ("client_closed", "client_launched", "window_found"),
        ("client_launched", "idle", "game_seen"),
    ]


def test_a_move_is_told_once_and_a_player_missed_on_one_frame_stays():
    rig = in_game()
    assert len(rig.told(PlayerMoved)) == 1
    rig.show((120, 40))
    rig.loop.turn()
    rig.show(marker=None)
    rig.loop.turn()
    assert rig.told(PlayerMoved) == []
    assert rig.world.seen.player is not None
    rig.show((130, 40))
    rig.loop.turn()
    assert [event.position.x for event in rig.told(PlayerMoved)] == [9 + 135]
    rig.clock.advance(3.0)
    rig.show(marker=None)
    rig.loop.turn()
    assert rig.world.seen.player is None
    assert rig.fsm.state is BotState.IDLE  # a covered minimap does not log the character out


def test_a_player_missing_for_long_has_the_minimap_measured_again_and_not_all_the_time():
    rig = in_game()
    calibrator = rig.vision.tracker.calibrator
    made = calibrator.count
    for _ in range(45):
        rig.clock.advance(1.0)
        rig.show(marker=None)
        rig.loop.turn()
    assert calibrator.count == made + 2  # 45 s and a little more, at one in 20 s


def test_a_closed_window_is_noticed_and_a_session_started_again_is_not():
    rig = in_game()
    rig.close_window()
    rig.loop.turn()
    assert rig.fsm.state is BotState.IDLE  # the capture may only be starting a new session
    rig.clock.advance(1.0)
    rig.loop.turn()
    assert rig.fsm.state is BotState.CLIENT_CLOSED
    seen = rig.world.seen
    assert (seen.window, seen.player, seen.ready) == (None, None, False)


def test_a_snapshot_comes_with_every_change_and_else_once_a_second():
    rig = LoopRig()
    stamps: list[int] = []
    publish = rig.surface.publish_snapshot
    rig.surface.publish_snapshot = lambda build: (stamps.append(1), publish(build))[1]  # type: ignore[method-assign]
    for _ in range(100):
        rig.loop.turn()
        rig.clock.advance(0.01)
    assert len(stamps) == 1
    rig.clock.advance(0.02)
    rig.loop.turn()
    assert len(stamps) == 2  # nothing has changed: the loop shows that it is alive
    rig.fsm.fire(Trigger.PAUSE)
    rig.loop.turn()
    assert len(stamps) == 3


def test_a_capture_that_stalls_makes_the_player_old_and_asks_for_a_new_measurement():
    rig = in_game()
    calibrator = rig.vision.tracker.calibrator
    made = calibrator.count
    for _ in range(25):  # the window is open and no frame comes
        rig.clock.advance(1.0)
        rig.loop.turn()
    seen = rig.world.seen
    assert (seen.has_window, seen.player, seen.ready) == (True, None, False)
    rig.show()
    rig.loop.turn()
    assert calibrator.count == made + 1
    assert (rig.world.seen.player is None, rig.world.seen.ready) == (False, True)


def test_a_capture_clock_that_counts_from_another_moment_does_no_harm():
    rig = LoopRig()
    source = rig.open_window()
    source.emit(bgra(screen()), captured_at=-5000.0)
    rig.vision.capture.step()
    rig.loop.turn()
    assert rig.world.seen.player is not None
    rig.clock.advance(0.5)
    rig.loop.turn()
    assert rig.world.seen.player is not None


def test_one_snapshot_agrees_with_itself_when_the_window_changes_size():
    rig = in_game()
    assert rig.source is not None
    rig.source.geometry = ClientGeometry(800, 600)
    rig.clock.advance(0.2)
    look = rig.world.look()
    rig.vision.capture.step()  # the capture has measured anew since the look
    status = rig.status.build()
    assert look.window is not None
    assert status.window == look.window
    assert status.capture.client_size == (look.window.width, look.window.height)


def test_the_trackers_get_the_phase_from_what_the_bot_thread_put_there():
    rig = LoopRig(state=BotState.ENABLED)
    farming = rig.feed.context
    assert farming.phase is GamePhase.FARMING
    rig.loop.turn()
    assert rig.feed.context is farming
    rig.keeper.fail()
    assert rig.feed.context.phase is GamePhase.IN_GAME


def test_an_intent_nobody_answers_is_logged_and_dropped():
    rig = LoopRig()
    rig.lanes.submit(Intent("dance", Lane.CRITICAL))
    with capture_logs() as logs:
        rig.loop.turn()
        rig.loop.turn()
        for _ in range(20):  # a watcher sees it on every frame
            rig.lanes.submit(Intent("dance", Lane.CRITICAL))
            rig.loop.turn()
    ignored = [line for line in logs if line["event"] == "bot.intent_ignored"]
    assert [(line["intent"], line["lane"]) for line in ignored] == [("dance", "critical")]


def test_a_step_that_times_out_holds_no_key():
    def step(_intent: Intent, _abort: object) -> None:
        rig.input.guard.down(resolve("left"))
        raise WaitTimeoutError("the walk timed out")

    rig = LoopRig(state=BotState.ENABLED, acts={"walk": step})
    rig.lanes.submit(Intent("walk", Lane.GAMEPLAY))
    rig.loop.turn()
    assert rig.sent.sent() == [("key_down", "left"), ("key_up", "left")]
    assert rig.fsm.state is BotState.ENABLED


def test_an_error_nobody_expected_is_the_state_until_a_person_resumes():
    def step(_intent: Intent, _abort: object) -> None:
        rig.input.guard.down(resolve("left"))
        raise ZeroDivisionError

    rig = LoopRig(state=BotState.ENABLED, acts={"walk": step})
    rig.lanes.submit(Intent("walk", Lane.GAMEPLAY))
    rig.loop.guarded_turn()
    assert rig.fsm.state is BotState.ERROR
    assert rig.input.guard.down_keys == frozenset()
    rig.surface.submit(command(BotCommand.RESUME))
    rig.loop.turn()
    assert rig.fsm.state is BotState.CLIENT_CLOSED  # there is no window


def test_a_critical_intent_does_not_wait_for_the_pause_after_a_failed_turn():
    answered = threading.Event()

    def fail(_intent: Intent, _step: object) -> None:
        raise ZeroDivisionError

    acts = {"walk": fail, "death": lambda _intent, _step: answered.set()}
    rig = LoopRig(state=BotState.ENABLED, acts=acts, threaded=True)
    rig.loop._settings = LoopSettings(failed_pause_s=60.0)
    rig.lanes.submit(Intent("walk", Lane.GAMEPLAY))
    rig.loop.start()
    try:
        until(lambda: rig.fsm.state is BotState.ERROR)
        rig.lanes.submit(Intent("death", Lane.CRITICAL))
        assert answered.wait(20.0)
    finally:
        assert rig.loop.stop(20.0)


def test_a_bot_thread_that_dies_asks_for_the_agents_end(monkeypatch: pytest.MonkeyPatch):
    rig = LoopRig(threaded=True)

    def broken() -> None:
        raise ZeroDivisionError

    monkeypatch.setattr(rig.world, "look", broken)
    monkeypatch.setattr(rig.keeper, "fail", broken)
    rig.loop.start()
    assert rig.stop.wait(20.0)
    assert (rig.stop.reason, rig.stop.failed) == ("bot_thread_failed", True)
    assert rig.loop.stop(20.0)


def test_failed_turns_are_timed_and_the_longest_is_of_all_turns():
    clock = FakeClock()
    times = TurnTimes(clock)
    for turn in range(SAMPLES + 100):
        times.add(0.5 if turn == SAMPLES + 50 else 0.001)
    clock.advance(10.0)
    times.add(0.001)
    assert (times.figures.longest_ms, times.figures.p95_ms) == (500.0, 1.0)
    assert times.figures.turns_per_s == round((SAMPLES + 101) / 10, 1)

    def slow_failure(_intent: Intent, _step: object) -> None:
        rig.clock.advance(11.0)
        raise ZeroDivisionError

    rig = LoopRig(state=BotState.ENABLED, acts={"walk": slow_failure})
    rig.lanes.submit(Intent("walk", Lane.GAMEPLAY))
    rig.loop.guarded_turn()
    assert rig.loop.times.figures.longest_ms == 11000.0


def test_who_answers_what_cannot_be_changed_afterwards():
    acts = {"walk": lambda _intent, _step: ran.append(1)}
    ran: list[int] = []
    rig = LoopRig(state=BotState.ENABLED, acts=acts)
    acts.clear()
    rig.lanes.submit(Intent("walk", Lane.GAMEPLAY))
    rig.loop.turn()
    assert ran == [1]


# --- commands ---------------------------------------------------------------------------------


def outcome(rig: LoopRig, name: BotCommand, number: int = 1) -> tuple[CommandState, str | None]:
    ack = rig.surface.submit(command(name, number))
    assert ack.reason is None
    rig.loop.turn()
    status = rig.surface.command(ack.command_id)
    assert status is not None
    return status.state, status.detail


def test_pause_outlives_the_game_window_and_resume_looks_again():
    rig = in_game()
    assert outcome(rig, BotCommand.PAUSE) == (CommandState.FINISHED, None)
    assert outcome(rig, BotCommand.PAUSE, 2) == (CommandState.FINISHED, "it was paused already")
    rig.close_window()
    rig.clock.advance(5.0)
    rig.loop.turn()
    assert rig.fsm.state is BotState.PAUSED
    rig.open_window()
    rig.show()
    rig.told(StateChanged)
    assert outcome(rig, BotCommand.RESUME) == (CommandState.FINISHED, None)
    assert [event.current for event in rig.told(StateChanged)] == [BotState.IDLE]  # straight there, no untrue state
    assert outcome(rig, BotCommand.RESUME, 2) == (CommandState.FINISHED, "it was not paused")


def test_an_agent_in_error_cannot_be_paused():
    rig = LoopRig(state=BotState.ERROR)
    state, detail = outcome(rig, BotCommand.PAUSE)
    assert state is CommandState.FAILED
    assert detail is not None
    assert "'error'" in detail


def test_an_error_during_a_pause_gives_way_to_the_pause():
    rig = LoopRig()
    outcome(rig, BotCommand.PAUSE)
    rig.keeper.fail()
    state, detail = outcome(rig, BotCommand.RESUME)
    assert (state, rig.fsm.state) == (CommandState.FINISHED, BotState.PAUSED)
    assert detail is not None
    assert "still is" in detail
    assert outcome(rig, BotCommand.RESUME, 2) == (CommandState.FINISHED, None)
    assert rig.fsm.state is BotState.CLIENT_CLOSED


@pytest.mark.parametrize("cause", ["pause", "error", "window lost"])
def test_what_was_planned_before_a_pause_an_error_or_a_lost_window_is_not_done_after_it(cause: str):
    ran: list[str] = []
    rig = LoopRig(acts={"login": lambda intent, _step: ran.append(intent.name)})
    rig.open_window()
    rig.show()
    rig.loop.turn()
    rig.lanes.submit(Intent("login", Lane.RECOVERY))
    if cause == "pause":
        rig.keeper.pause()
    elif cause == "error":
        rig.keeper.fail()
    else:
        rig.close_window()
        rig.clock.advance(2.0)
    rig.keeper.follow(rig.world.look())
    if cause != "window lost":
        rig.lanes.submit(Intent("login", Lane.RECOVERY))  # and what came in while nothing was served
        rig.keeper.resume(rig.world.seen)
    for _ in range(3):
        rig.loop.turn()
    assert ran == []
    rig.lanes.submit(Intent("login", Lane.RECOVERY))
    rig.loop.turn()
    assert ran == ["login"]


def test_stop_asks_the_program_to_end():
    rig = LoopRig()
    assert not rig.stop.wait(0)
    assert outcome(rig, BotCommand.STOP) == (CommandState.FINISHED, "the agent is stopping")
    assert (rig.stop.wait(0), rig.stop.reason) == (True, "command")


@pytest.mark.parametrize("name", [BotCommand.START, BotCommand.RELOAD, BotCommand.RESTART])
def test_what_this_agent_has_nothing_for_is_refused_with_a_reason(name: BotCommand):
    rig = LoopRig()
    ack = rig.surface.submit(command(name))
    assert ack.reason is RejectReason.REFUSED
    assert ack.detail


def test_a_command_waits_while_something_critical_is_there():
    order: list[str] = []
    rig = LoopRig(acts={"death": lambda intent, _abort: order.append(intent.name)})
    rig.surface.submit(command(BotCommand.PAUSE))
    rig.lanes.submit(Intent("death", Lane.CRITICAL))
    rig.loop.turn()
    assert (order, rig.fsm.state) == (["death"], BotState.CLIENT_CLOSED)
    rig.loop.turn()
    assert rig.fsm.state is BotState.PAUSED
