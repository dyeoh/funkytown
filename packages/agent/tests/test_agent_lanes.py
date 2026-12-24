"""The three priority lanes and preemption (ADR-0003), steps that take long, and the table of states."""

import threading
from collections.abc import Callable
from itertools import pairwise

import pytest
from agent_rig import LoopRig, command
from maple_agent.runtime import TICK_EVERY_S, Intent, IntentLanes, Lane, StepContext, Trigger, new_state_machine
from maple_agent.runtime.bot import CRITICAL_RUN
from maple_agent.runtime.states import game_phase, transitions
from maple_contracts.api.v1 import BotCommand, BotState, CommandState
from maple_core.errors import AbortedError, IllegalTransitionError
from maple_core.fsm import ANY
from maple_core.timing import FakeClock
from maple_input.keys import resolve
from maple_vision.minimap.calibration import GamePhase

LEFT, ATTACK = resolve("left"), resolve("a")


def critical(name: str = "death", detail: object = None) -> Intent:
    return Intent(name, Lane.CRITICAL, detail)


def names(lanes: IntentLanes) -> list[str]:
    """Everything that waits, taken."""
    taken = []
    while (intent := lanes.take(Lane.GAMEPLAY)) is not None:
        taken.append(intent.name)
    return taken


def test_the_most_urgent_lane_goes_first_and_a_lane_keeps_its_order():
    lanes = IntentLanes()
    for name, lane in (("walk", Lane.GAMEPLAY), ("login", Lane.RECOVERY), ("relog", Lane.RECOVERY)):
        assert lanes.submit(Intent(name, lane))
    assert lanes.take(Lane.CRITICAL) is None
    assert names(lanes) == ["login", "relog", "walk"]


def test_one_intent_of_a_name_waits_and_it_is_the_newest():
    lanes = IntentLanes(capacity=2)
    for frame in range(40):
        assert lanes.submit(critical("lie detector", frame))
    assert lanes.submit(critical("death"))  # forty of the other have not crowded it out
    assert lanes.take(Lane.GAMEPLAY) == critical("lie detector", 39)
    assert lanes.take(Lane.GAMEPLAY) == critical("death")
    assert lanes.take(Lane.GAMEPLAY) is None


def test_a_critical_intent_fires_the_alarm_and_flushes_gameplay_but_not_recovery():
    lanes = IntentLanes()
    lanes.submit(Intent("walk", Lane.GAMEPLAY))
    lanes.submit(Intent("login", Lane.RECOVERY))
    before = lanes.alarm
    assert not before.fired
    lanes.submit(critical())
    assert (before.fired, before.reason) == (True, "critical: death")
    lanes.submit(Intent("walk on", Lane.GAMEPLAY))  # planned before anybody could know
    assert names(lanes) == ["death", "login"]


def test_the_alarm_lasts_while_anything_critical_waits_and_an_old_one_for_ever():
    lanes = IntentLanes()
    old = lanes.alarm
    lanes.submit(critical("death"))
    lanes.submit(critical("disconnect"))
    assert lanes.take(Lane.CRITICAL) == critical("death")
    assert lanes.alarm.fired  # the other one still waits
    assert lanes.take(Lane.CRITICAL) == critical("disconnect")
    assert not lanes.alarm.fired
    assert old.fired  # a step that still holds it must not think that all is well again


def test_a_full_lane_refuses_another_name_and_a_critical_one_ends_the_step_all_the_same():
    lanes = IntentLanes(capacity=1)
    assert lanes.submit(critical())
    step = lanes.step_token(Lane.GAMEPLAY)
    lanes.submit(Intent("walk", Lane.GAMEPLAY))
    assert not lanes.submit(critical("disconnect"))
    assert (step.fired, lanes.alarm.fired) == (True, True)
    assert names(lanes) == ["death"]


def test_a_closed_lane_takes_and_gives_nothing_and_ends_every_step():
    lanes = IntentLanes()
    steps = [lanes.step_token(lane) for lane in Lane]
    lanes.submit(Intent("login", Lane.RECOVERY))
    lanes.close()
    assert not lanes.submit(critical())
    assert lanes.take(Lane.GAMEPLAY) is None
    assert all(step.fired for step in steps)
    assert (lanes.alarm.fired, lanes.respite().fired, lanes.closed) == (True, True, True)


def test_a_lane_that_holds_nothing_makes_no_sense():
    with pytest.raises(ValueError, match="at least one"):
        IntentLanes(capacity=0)


# --- in the loop ------------------------------------------------------------------------------


def test_a_critical_intent_ends_the_running_step_lets_go_of_every_key_and_is_answered_next():
    order: list[object] = []

    def combo(_intent: Intent, step: StepContext) -> None:
        rig.input.guard.hold(ATTACK)
        rig.input.guard.down(LEFT)
        rig.lanes.submit(Intent("combo", Lane.GAMEPLAY))  # what is queued behind it
        rig.lanes.submit(critical())  # as a watcher's thread does it, in the middle of the step
        order.append("handed in")
        step.sleep(5.0)
        order.append("the combo went on")

    def answer(intent: Intent, step: StepContext) -> None:
        order.append((intent.name, step.abort.fired, rig.input.guard.down_keys | rig.input.guard.holds))

    rig = LoopRig(state=BotState.ENABLED, acts={"combo": combo, "death": answer})
    rig.lanes.submit(Intent("combo", Lane.GAMEPLAY))
    for _ in range(3):  # the third finds the queued combo gone
        rig.loop.turn()
    assert order == ["handed in", ("death", False, frozenset())]
    assert sorted(rig.sent.sent()[:2]) == [("key_down", "a"), ("key_down", "left")]
    assert sorted(rig.sent.sent()[2:]) == [("key_up", "a"), ("key_up", "left")]


def test_a_critical_intent_that_comes_after_the_loop_has_looked_for_one_finds_no_key_down():
    held: list[object] = []
    rig = LoopRig(
        state=BotState.ENABLED,
        acts={"death": lambda _intent, _step: held.append(rig.input.guard.holds)},
    )
    rig.input.guard.hold(ATTACK)
    look = rig.world.look

    def look_while_it_comes_in() -> object:  # between the look for a CRITICAL intent and the taking of one
        rig.lanes.submit(critical())
        return look()

    rig.world.look = look_while_it_comes_in  # type: ignore[method-assign, assignment]
    rig.loop.turn()
    assert held == [frozenset()]


def test_a_detection_on_every_frame_does_not_end_its_own_answer():
    answered: list[object] = []

    def solve(intent: Intent, step: StepContext) -> None:
        for frame in range(5):
            rig.lanes.submit(critical("lie detector", frame))
            rig.lanes.submit(critical("death"))
            step.sleep(0.2)
        answered.append(intent.detail)

    rig = LoopRig(acts={"lie detector": solve, "death": lambda intent, _step: answered.append(intent.name)})
    rig.lanes.submit(critical("lie detector", "first"))
    rig.loop.turn()
    assert answered == ["first"]  # it was not aborted
    rig.loop.turn()
    assert answered == ["first", 4]  # one more, with the newest detail, and then the other
    rig.loop.turn()
    assert answered == ["first", 4, "death"]


def test_only_a_stop_ends_a_critical_step():
    def solve(_intent: Intent, step: StepContext) -> None:
        rig.lanes.close()
        with pytest.raises(AbortedError, match="stopping"):
            step.sleep(5.0)
        ended.append(True)

    ended: list[bool] = []
    rig = LoopRig(acts={"death": solve})
    rig.lanes.submit(critical())
    rig.loop.turn()
    assert ended == [True]


def test_nothing_is_done_once_the_lanes_are_closed():
    rig = LoopRig()
    rig.surface.submit(command(BotCommand.PAUSE))
    rig.lanes.close()
    looks: list[int] = []
    rig.world.look = lambda: looks.append(1)  # type: ignore[method-assign, assignment, return-value]
    rig.loop.turn()
    assert (looks, rig.fsm.state, rig.surface.snapshot()) == ([], BotState.CLIENT_CLOSED, None)


def test_a_real_wait_is_ended_from_another_thread():
    held, answered = threading.Event(), threading.Event()

    def combo(_intent: Intent, step: StepContext) -> None:
        with rig.input.guard.held(LEFT):
            held.set()
            step.sleep(60.0)

    rig = LoopRig(
        state=BotState.ENABLED, acts={"combo": combo, "death": lambda _intent, _step: answered.set()}, threaded=True
    )
    rig.lanes.submit(Intent("combo", Lane.GAMEPLAY))
    rig.loop.start()
    try:
        assert held.wait(20.0)
        rig.lanes.submit(critical())
        assert answered.wait(20.0)
        assert rig.sent.sent()[:2] == [("key_down", "left"), ("key_up", "left")]
    finally:
        assert rig.loop.stop(20.0)


@pytest.mark.parametrize(
    ("state", "answered"),
    [
        (BotState.ENABLED, ["login", "walk"]),
        (BotState.CLIENT_CLOSED, ["login"]),
        (BotState.PAUSED, []),
        (BotState.ERROR, []),
    ],
)
def test_the_state_says_which_lanes_are_served(state: BotState, answered: list[str]):
    ran: list[str] = []
    acts = dict.fromkeys(("walk", "login", "death"), lambda intent, _step: ran.append(intent.name))
    rig = LoopRig(state=state, acts=acts)
    rig.lanes.submit(Intent("walk", Lane.GAMEPLAY))
    rig.lanes.submit(Intent("login", Lane.RECOVERY))
    for _ in range(3):
        rig.loop.turn()
    assert ran == answered
    rig.lanes.submit(critical())
    rig.loop.turn()
    assert ran == [*answered, "death"]  # whatever the state


def test_critical_intents_without_an_end_do_not_keep_a_command_out_for_ever():
    def again(intent: Intent, _step: StepContext) -> None:
        rig.lanes.submit(intent)

    rig = LoopRig(acts={"death": again})
    rig.lanes.submit(critical())
    rig.surface.submit(command(BotCommand.PAUSE))
    for _ in range(CRITICAL_RUN):
        rig.loop.turn()
    assert rig.fsm.state is BotState.CLIENT_CLOSED
    rig.loop.turn()
    assert rig.fsm.state is BotState.PAUSED


# --- a step that takes long -------------------------------------------------------------------


def long_step(lane: Lane, during: Callable[[LoopRig], None]) -> tuple[LoopRig, list[str]]:
    """A rig whose step in ``lane`` waited for 25 s, with ``during`` called after a second; and how that went."""
    told: list[str] = []

    def act(_intent: Intent, step: StepContext) -> None:
        rig.input.guard.down(LEFT)
        step.sleep(1.0)
        during(rig)
        try:
            step.sleep(24.0)
        except AbortedError as exc:
            told.append(f"{exc.reason} after {rig.clock.now() - 101.0:.1f} s")
            raise
        rig.input.guard.up(LEFT)
        told.append("done")

    rig = LoopRig(state=BotState.ENABLED, acts={"step": act})
    rig.lanes.submit(Intent("step", lane))
    rig.loop.turn()
    assert rig.input.guard.down_keys == frozenset()
    return rig, told


@pytest.mark.parametrize("lane", list(Lane))
def test_a_stop_ends_any_step_at_once(lane: Lane):
    rig, told = long_step(lane, lambda rig: rig.surface.submit(command(BotCommand.STOP)))
    assert told == ["stop after 0.0 s"]
    assert rig.stop.asked
    status = rig.surface.command("stop1")
    assert status is not None
    assert status.state is CommandState.FINISHED


@pytest.mark.parametrize("lane", [Lane.RECOVERY, Lane.GAMEPLAY])
def test_a_pause_ends_a_step_that_is_not_critical(lane: Lane):
    rig, told = long_step(lane, lambda rig: rig.surface.submit(command(BotCommand.PAUSE)))
    assert (told, rig.fsm.state) == (["pause after 0.0 s"], BotState.PAUSED)


def test_a_pause_waits_for_a_critical_step():
    rig, told = long_step(Lane.CRITICAL, lambda rig: rig.surface.submit(command(BotCommand.PAUSE)))
    assert (told, rig.fsm.state) == (["done"], BotState.ENABLED)


def test_a_resume_sent_before_a_pause_does_not_undo_it():
    def both(rig: LoopRig) -> None:
        rig.surface.submit(command(BotCommand.RESUME))
        rig.surface.submit(command(BotCommand.PAUSE))

    rig, told = long_step(Lane.GAMEPLAY, both)
    rig.loop.turn()
    assert (told, rig.fsm.state) == (["pause after 0.0 s"], BotState.PAUSED)


def test_the_agent_is_seen_to_live_during_a_long_step():
    stamps: list[float] = []
    clock = FakeClock(100.0)
    rig = LoopRig(clock=clock, state=BotState.ENABLED, acts={"step": lambda _intent, step: step.sleep(25.0)})
    publish = rig.surface.publish_snapshot

    def noted(build: Callable[[], object]) -> None:
        stamps.append(clock.now())
        publish(build)  # type: ignore[arg-type]

    rig.surface.publish_snapshot = noted  # type: ignore[method-assign]
    rig.lanes.submit(Intent("step", Lane.GAMEPLAY))
    rig.loop.turn()
    gaps = [later - earlier for earlier, later in pairwise(stamps)]
    assert len(stamps) >= 22
    assert max(gaps) <= 1.0 + 2 * TICK_EVERY_S


# --- the states -------------------------------------------------------------------------------

CLOSED, LAUNCHED, IDLE = BotState.CLIENT_CLOSED, BotState.CLIENT_LAUNCHED, BotState.IDLE
PAUSED, ERROR = BotState.PAUSED, BotState.ERROR
ALLOWED = {
    (CLOSED, Trigger.WINDOW_FOUND): LAUNCHED,
    (LAUNCHED, Trigger.WINDOW_LOST): CLOSED,
    (IDLE, Trigger.WINDOW_LOST): CLOSED,
    (LAUNCHED, Trigger.GAME_SEEN): IDLE,
    (CLOSED, Trigger.PAUSE): PAUSED,
    (LAUNCHED, Trigger.PAUSE): PAUSED,
    (IDLE, Trigger.PAUSE): PAUSED,
    (BotState.ENABLED, Trigger.PAUSE): PAUSED,
    (ERROR, Trigger.RESUME_PAUSED): PAUSED,
    **{(held, Trigger.RESUME_CLOSED): CLOSED for held in (PAUSED, ERROR)},
    **{(held, Trigger.RESUME_LAUNCHED): LAUNCHED for held in (PAUSED, ERROR)},
    **{(held, Trigger.RESUME_IDLE): IDLE for held in (PAUSED, ERROR)},
}


@pytest.mark.parametrize("state", list(BotState))
@pytest.mark.parametrize("trigger", list(Trigger))
def test_every_pair_of_the_table(state: BotState, trigger: Trigger):
    fsm = new_state_machine(FakeClock(), state)
    target = ERROR if trigger is Trigger.FAIL else ALLOWED.get((state, trigger))
    if target is None:
        with pytest.raises(IllegalTransitionError):
            fsm.fire(trigger)
        assert fsm.state is state
    else:
        assert fsm.fire(trigger) is target


def test_the_states_of_later_parts_have_no_way_in():
    reachable = {transition.target for transition in transitions().values()} | {new_state_machine().state}
    assert reachable == {CLOSED, LAUNCHED, IDLE, PAUSED, ERROR}
    assert {state for state, _ in transitions() if state != ANY} - reachable == {BotState.ENABLED}


def test_the_minimap_is_looked_for_in_every_state_and_saved_only_while_farming():
    phases = {state: game_phase(state) for state in BotState}
    assert phases.pop(BotState.ENABLED) is GamePhase.FARMING
    assert set(phases.values()) == {GamePhase.IN_GAME}
