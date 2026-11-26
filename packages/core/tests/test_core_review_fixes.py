"""Regression tests for the P0 review findings (Gemini review, 2026-11-27)."""

import gc
import threading
import time
import tomllib
from enum import Enum
from pathlib import Path

import pytest
from maple_core.bus import EventBus, Subscription
from maple_core.fsm import StateMachine, Transition
from maple_core.settings import load_settings, strip_none, write_toml
from maple_core.timing import NEVER, AbortToken, FakeClock, sleep
from pydantic import BaseModel

# --- AbortToken: NEVER immutable, push-based children -------------------------


def test_never_cannot_be_fired_and_still_sleeps():
    with pytest.raises(RuntimeError, match="NEVER cannot be fired"):
        NEVER.fire("oops")
    assert not NEVER.fired
    start = time.perf_counter()
    sleep(0.02)  # default abort=NEVER must still behave as a plain sleep
    assert time.perf_counter() - start >= 0.015


def test_grandchild_wakes_immediately_without_polling():
    root = AbortToken()
    grandchild = root.child().child()
    woke: list[float] = []

    def waiter() -> None:
        start = time.perf_counter()
        grandchild.wait(5.0)
        woke.append(time.perf_counter() - start)

    thread = threading.Thread(target=waiter)
    thread.start()
    time.sleep(0.05)
    root.fire("lie_detector")
    thread.join(2.0)
    assert woke
    assert woke[0] < 0.5
    assert grandchild.reason == "lie_detector"


def test_child_created_after_fire_is_already_fired():
    parent = AbortToken()
    parent.fire("death")
    child = parent.child()
    assert child.fired
    assert child.reason == "death"


def test_children_are_weakly_held():
    parent = AbortToken()
    for _ in range(100):
        parent.child()
    gc.collect()
    assert len(parent._children) == 0


def test_fake_clock_sleep_never_blocks():
    clock = FakeClock()
    sleep(10.0, clock=clock)
    assert clock.now() == 10.0


# --- bus: exact drop-oldest under concurrency, slow-handler report ------------


def test_drop_oldest_is_exact_under_concurrent_publishers():
    sub = Subscription(types=(int,), maxsize=50)
    per_thread, threads = 2000, 8

    def publish(base: int) -> None:
        for i in range(per_thread):
            sub.offer(base + i)

    workers = [threading.Thread(target=publish, args=(t * per_thread,)) for t in range(threads)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    kept = sub.drain()
    assert len(kept) == 50
    assert sub.dropped == per_thread * threads - 50


def test_get_blocks_until_offer_then_times_out():
    sub = Subscription(types=(int,), maxsize=4)
    threading.Timer(0.03, sub.offer, args=(7,)).start()
    assert sub.get(timeout=2.0) == 7
    assert sub.get(timeout=0.01) is None


def test_slow_sync_handler_is_reported(caplog: pytest.LogCaptureFixture):
    bus = EventBus()
    bus.subscribe(int, lambda _: time.sleep(0.02))
    with caplog.at_level("WARNING", logger="maple_core.bus"):
        bus.publish(1)
    assert any("slow sync event handler" in r.message for r in caplog.records)


# --- FSM: notifications in commit order, re-entrant fire ----------------------


class S(Enum):
    A = 1
    B = 2
    C = 3


def test_reentrant_fire_from_listener_delivers_in_commit_order():
    table = {(S.A, "go"): Transition(S.B), (S.B, "go"): Transition(S.C)}
    fsm = StateMachine(S.A, table, clock=FakeClock())
    seen: list[tuple[S, S]] = []

    def chain(change) -> None:  # fires again from inside a notification
        if change.current is S.B:
            fsm.fire("go")

    fsm.on_change(chain)
    fsm.on_change(lambda c: seen.append((c.previous, c.current)))
    fsm.fire("go")
    assert seen == [(S.A, S.B), (S.B, S.C)]
    assert fsm.state is S.C


def test_failing_listener_does_not_block_later_ones():
    fsm = StateMachine(S.A, {(S.A, "go"): Transition(S.B)}, clock=FakeClock())
    seen: list[S] = []

    def boom(_) -> None:
        raise RuntimeError("listener bug")

    fsm.on_change(boom)
    fsm.on_change(lambda c: seen.append(c.current))
    fsm.fire("go")
    assert seen == [S.B]


# --- settings: real TOML writer ------------------------------------------------


class Hotkey(BaseModel):
    key: str
    hold_s: float | None = None


class Tricky(BaseModel):
    note: str = 'quote " backslash \\ tab \t unicode é'
    optional: int | None = None
    keys: list[Hotkey] = [Hotkey(key="f1", hold_s=0.6), Hotkey(key="ctrl")]
    tags: list[str | None] = ["a", None, "b"]


def test_write_toml_handles_lists_of_tables_none_and_escapes(tmp_path: Path):
    path = tmp_path / "s.toml"
    write_toml(Tricky(), path)
    raw = path.read_bytes()
    assert b"\r\n" not in raw  # LF on every OS
    data = tomllib.loads(raw.decode("utf-8"))  # must be valid TOML 1.0
    assert data["keys"] == [{"key": "f1", "hold_s": 0.6}, {"key": "ctrl"}]
    assert "optional" not in data
    assert data["tags"] == ["a", "b"]
    reloaded = load_settings(Tricky, path, environ={})
    assert reloaded.note == Tricky().note
    assert reloaded.keys == Tricky().keys


def test_strip_none_recurses_into_lists_and_dicts():
    assert strip_none({"a": None, "b": [1, None, {"c": None, "d": 2}]}) == {"b": [1, {"d": 2}]}
