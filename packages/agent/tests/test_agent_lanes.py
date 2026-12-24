"""The three priority lanes and preemption (ADR-0003), and the table of states."""

import pytest
from agent_rig import LoopRig, until
from maple_agent.runtime import Intent, IntentLanes, Lane, Trigger, new_state_machine
from maple_agent.runtime.states import game_phase, transitions
from maple_contracts.api.v1 import BotState
from maple_core.errors import IllegalTransitionError
from maple_core.fsm import ANY
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Deadline, FakeClock, sleep
from maple_input.keys import resolve
from maple_vision.minimap.calibration import GamePhase

LEFT, ATTACK = resolve("left"), resolve("a")


def critical(name: str = "death") -> Intent:
    return Intent(name, Lane.CRITICAL)


def test_the_most_urgent_lane_goes_first_and_a_lane_keeps_its_order():
    lanes = IntentLanes()
    for name, lane in (("walk", Lane.GAMEPLAY), ("login", Lane.RECOVERY), ("relog", Lane.RECOVERY)):
        assert lanes.submit(Intent(name, lane))
    assert lanes.take(Lane.CRITICAL) is None
    taken = [lanes.take(Lane.GAMEPLAY) for _ in range(4)]
    assert [intent and intent.name for intent in taken] == ["login", "relog", "walk", None]


def test_a_critical_intent_fires_the_token_and_flushes_gameplay_but_not_recovery():
    lanes = IntentLanes()
    lanes.submit(Intent("walk", Lane.GAMEPLAY))
    lanes.submit(Intent("login", Lane.RECOVERY))
    assert not lanes.abort.fired
    lanes.submit(critical())
    assert (lanes.abort.fired, lanes.abort.reason) == (True, "critical: death")
    lanes.submit(Intent("walk on", Lane.GAMEPLAY))  # planned before anybody could know
    taken = lanes.take(Lane.GAMEPLAY)
    assert taken is not None
    assert taken.name == "death"
    assert not lanes.abort.fired  # the step that answers it must be able to wait
    assert [lanes.take(Lane.GAMEPLAY), lanes.take(Lane.GAMEPLAY)] == [Intent("login", Lane.RECOVERY), None]


def test_other_lanes_do_not_preempt():
    lanes = IntentLanes()
    lanes.submit(Intent("login", Lane.RECOVERY))
    lanes.submit(Intent("walk", Lane.GAMEPLAY))
    assert not lanes.abort.fired


def test_a_full_lane_refuses_and_a_closed_one_takes_and_gives_nothing():
    lanes = IntentLanes(capacity=1)
    assert lanes.submit(critical())
    assert not lanes.submit(critical("disconnect"))
    assert lanes.abort.fired
    lanes.close()
    assert not lanes.submit(critical())
    assert lanes.take(Lane.GAMEPLAY) is None
    assert (lanes.abort.fired, lanes.closed) == (True, True)


# --- in the loop ------------------------------------------------------------------------------


def test_a_critical_intent_ends_the_running_step_lets_go_of_every_key_and_is_answered_next():
    order: list[object] = []

    def combo(_intent: Intent, abort: AbortToken) -> None:
        rig.input.guard.hold(ATTACK)
        rig.input.guard.down(LEFT)
        rig.lanes.submit(Intent("combo", Lane.GAMEPLAY))  # what is queued behind it
        rig.lanes.submit(critical())  # as a watcher's thread does it, in the middle of the step
        order.append("handed in")
        sleep(5.0, abort, rig.clock)
        order.append("the combo went on")

    def answer(intent: Intent, abort: AbortToken) -> None:
        order.append((intent.name, abort.fired, sorted(rig.input.guard.down_keys | rig.input.guard.holds, key=str)))

    rig = LoopRig(state=BotState.ENABLED, acts={"combo": combo, "death": answer})
    rig.lanes.submit(Intent("combo", Lane.GAMEPLAY))
    rig.loop.turn()
    rig.loop.turn()
    assert order == ["handed in", ("death", False, [])]
    assert sorted(rig.sent.sent()[:2]) == [("key_down", "a"), ("key_down", "left")]
    assert sorted(rig.sent.sent()[2:]) == [("key_up", "a"), ("key_up", "left")]
    rig.loop.turn()  # the queued combo is gone
    assert order[-1] == ("death", False, [])


def test_a_real_wait_is_ended_from_another_thread():
    held, answered = AbortToken(), AbortToken()

    def combo(_intent: Intent, abort: AbortToken) -> None:
        with rig.input.guard.held(LEFT):
            held.fire()
            sleep(60.0, abort)

    rig = LoopRig(
        state=BotState.ENABLED,
        acts={"combo": combo, "death": lambda _intent, _abort: answered.fire()},
        loop_clock=SYSTEM_CLOCK,
    )
    rig.lanes.submit(Intent("combo", Lane.GAMEPLAY))
    rig.loop.start()
    try:
        until(lambda: held.fired)
        rig.lanes.submit(critical())
        until(lambda: answered.fired)
        assert rig.sent.sent()[:2] == [("key_down", "left"), ("key_up", "left")]
    finally:
        assert rig.loop.stop(Deadline.after(20.0))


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
    names: list[str] = []
    acts = dict.fromkeys(("walk", "login", "death"), lambda intent, _abort: names.append(intent.name))
    rig = LoopRig(state=state, acts=acts)
    rig.lanes.submit(Intent("walk", Lane.GAMEPLAY))
    rig.lanes.submit(Intent("login", Lane.RECOVERY))
    for _ in range(3):
        rig.loop.turn()
    assert names == answered
    rig.lanes.submit(critical())
    rig.loop.turn()
    assert names == [*answered, "death"]  # whatever the state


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
    (PAUSED, Trigger.RESUME): LAUNCHED,
    (ERROR, Trigger.RESUME): LAUNCHED,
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
    assert {state for state, _ in transitions() if state != ANY} <= reachable


def test_the_minimap_is_looked_for_in_every_state_and_saved_only_while_farming():
    phases = {state: game_phase(state) for state in BotState}
    assert phases.pop(BotState.ENABLED) is GamePhase.FARMING
    assert set(phases.values()) == {GamePhase.IN_GAME}
