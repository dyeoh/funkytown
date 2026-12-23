"""Event bus delivery/isolation and FSM transition enforcement."""

import threading
from dataclasses import dataclass
from enum import Enum

import pytest
from maple_core.bus import EventBus
from maple_core.errors import IllegalTransitionError
from maple_core.fsm import ANY, StateMachine, Transition
from maple_core.timing import FakeClock


@dataclass(frozen=True)
class Ping:
    n: int


@dataclass(frozen=True)
class Pong(Ping):
    pass


def test_handlers_receive_matching_types_including_subclasses():
    bus = EventBus()
    seen: list[object] = []
    bus.subscribe(Ping, seen.append)
    bus.publish(Ping(1))
    bus.publish(Pong(2))
    bus.publish("ignored")
    assert seen == [Ping(1), Pong(2)]


def test_failing_handler_does_not_break_others():
    bus = EventBus()
    seen: list[object] = []

    def boom(_: object) -> None:
        raise RuntimeError("bad subscriber")

    bus.subscribe(Ping, boom)
    bus.subscribe(Ping, seen.append)
    bus.publish(Ping(1))
    assert seen == [Ping(1)]


def test_unsubscribe_stops_delivery():
    bus = EventBus()
    seen: list[object] = []
    unsubscribe = bus.subscribe(Ping, seen.append)
    unsubscribe()
    bus.publish(Ping(1))
    assert seen == []


def test_queue_subscription_drops_oldest_when_full():
    bus = EventBus()
    sub = bus.subscribe_queue(Ping, maxsize=3)
    for i in range(5):
        bus.publish(Ping(i))
    assert [e.n for e in sub.drain()] == [2, 3, 4]
    assert sub.dropped == 2
    assert sub.get(timeout=0.01) is None


def test_a_closed_queue_wakes_its_reader_and_keeps_what_it_had():
    sub = EventBus().subscribe_queue(Ping)
    answers: list[object] = ["nothing yet"]
    reader = threading.Thread(target=lambda: answers.append(sub.get(timeout=20)), daemon=True)
    reader.start()
    sub.close()
    reader.join(10)  # far less than the reader's own timeout
    assert answers == ["nothing yet", None]

    late = EventBus().subscribe_queue(Ping)
    late.offer(Ping(1))
    late.close()
    late.offer(Ping(2))
    assert (late.get(timeout=0), late.get(timeout=20)) == (Ping(1), None)


class S(Enum):
    IDLE = 1
    ENABLED = 2
    LIE_DETECTOR = 3
    ERROR = 4


def _machine(allow: dict[str, bool]) -> StateMachine[S]:
    table = {
        (S.IDLE, "start"): Transition(S.ENABLED),
        (S.ENABLED, "stop"): Transition(S.IDLE),
        (S.ENABLED, "lie_detector"): Transition(S.LIE_DETECTOR, guard=lambda: allow["ld"]),
        (ANY, "fatal"): Transition(S.ERROR),
    }
    return StateMachine(S.IDLE, table, clock=FakeClock())


def test_fsm_follows_table_and_notifies():
    fsm = _machine({"ld": True})
    changes = []
    fsm.on_change(changes.append)
    assert fsm.fire("start") is S.ENABLED
    assert fsm.fire("lie_detector") is S.LIE_DETECTOR
    assert [(c.previous, c.current, c.trigger) for c in changes] == [
        (S.IDLE, S.ENABLED, "start"),
        (S.ENABLED, S.LIE_DETECTOR, "lie_detector"),
    ]


def test_fsm_rejects_unknown_trigger_and_refused_guard():
    fsm = _machine({"ld": False})
    with pytest.raises(IllegalTransitionError, match="no transition"):
        fsm.fire("stop")
    fsm.fire("start")
    assert not fsm.can_fire("lie_detector")
    with pytest.raises(IllegalTransitionError, match="guard"):
        fsm.fire("lie_detector")
    assert fsm.state is S.ENABLED


def test_fsm_wildcard_source():
    fsm = _machine({"ld": True})
    assert "fatal" in fsm.triggers()
    assert fsm.fire("fatal") is S.ERROR
