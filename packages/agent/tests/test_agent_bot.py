"""The bot loop a turn at a time: what it sees, what it tells, and the commands it takes."""

import pytest
from agent_rig import NOW, LoopRig, command
from maple_agent.runtime import Intent, Lane, Trigger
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
from maple_input.keys import resolve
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
    assert rig.world.player is not None
    rig.show((130, 40))
    rig.loop.turn()
    assert [event.position.x for event in rig.told(PlayerMoved)] == [9 + 135]
    rig.clock.advance(3.0)
    rig.show(marker=None)
    rig.loop.turn()
    assert rig.world.player is None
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
    assert (rig.world.window, rig.world.player, rig.world.ready) == (None, None, False)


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


def test_an_intent_nobody_answers_is_logged_and_dropped():
    rig = LoopRig()
    rig.lanes.submit(Intent("rune", Lane.CRITICAL))
    with capture_logs() as logs:
        rig.loop.turn()
        rig.loop.turn()
    ignored = [line for line in logs if line["event"] == "bot.intent_ignored"]
    assert [(line["intent"], line["lane"]) for line in ignored] == [("rune", "critical")]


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
    rig.loop._guarded_turn()
    assert rig.fsm.state is BotState.ERROR
    assert rig.input.guard.down_keys == frozenset()
    rig.surface.submit(command(BotCommand.RESUME))
    rig.loop.turn()
    rig.loop.turn()
    assert rig.fsm.state is BotState.CLIENT_CLOSED  # it looked, and there is no window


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
    assert outcome(rig, BotCommand.RESUME) == (CommandState.FINISHED, None)
    rig.loop.turn()
    assert rig.fsm.state is BotState.IDLE
    assert outcome(rig, BotCommand.RESUME, 2) == (CommandState.FINISHED, "it was not paused")


def test_an_agent_in_error_cannot_be_paused():
    rig = LoopRig(state=BotState.ERROR)
    state, detail = outcome(rig, BotCommand.PAUSE)
    assert state is CommandState.FAILED
    assert detail is not None
    assert "'error'" in detail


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
