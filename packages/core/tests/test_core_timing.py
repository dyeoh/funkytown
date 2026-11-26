"""Deadlines, abort tokens and interruptible waits."""

import threading
import time

import pytest
from maple_core.errors import AbortedError, WaitTimeoutError
from maple_core.timing import AbortToken, Deadline, FakeClock, sleep, wait_until


def test_deadline_remaining_and_check_with_fake_clock():
    clock = FakeClock()
    deadline = Deadline.after(2.0, clock)
    assert deadline.remaining() == pytest.approx(2.0)
    clock.advance(1.5)
    assert not deadline.expired
    clock.advance(1.0)
    assert deadline.expired
    assert deadline.remaining() == 0.0
    with pytest.raises(WaitTimeoutError):
        deadline.check("thing")


def test_sub_deadline_never_exceeds_parent():
    clock = FakeClock()
    parent = Deadline.after(1.0, clock)
    assert parent.sub(5.0).expires_at == parent.expires_at
    assert parent.sub(0.25).expires_at == pytest.approx(0.25)


def test_sleep_is_preempted_by_abort_from_another_thread():
    token = AbortToken()
    threading.Timer(0.05, token.fire, args=("lie_detector",)).start()
    start = time.perf_counter()
    with pytest.raises(AbortedError, match="lie_detector"):
        sleep(5.0, token)
    assert time.perf_counter() - start < 1.0


def test_child_token_fires_with_parent_and_reset_clears():
    parent = AbortToken()
    child = parent.child()
    assert not child.fired
    parent.fire("death")
    assert child.fired
    assert child.reason == "death"
    with pytest.raises(AbortedError):
        child.check()
    parent.reset()
    assert not child.fired


def test_child_token_wait_returns_when_parent_fires():
    parent = AbortToken()
    child = parent.child()
    threading.Timer(0.03, parent.fire).start()
    assert child.wait(2.0) is True


def test_wait_until_succeeds_times_out_and_aborts():
    clock = FakeClock()
    calls = {"n": 0}

    def ready() -> bool:
        calls["n"] += 1
        return calls["n"] >= 3

    wait_until(ready, Deadline.after(1.0, clock), poll_s=0.01)
    assert calls["n"] == 3
    with pytest.raises(WaitTimeoutError):
        wait_until(lambda: False, Deadline.after(0.05, clock), poll_s=0.01)
    token = AbortToken()
    token.fire("stop")
    with pytest.raises(AbortedError):
        wait_until(lambda: False, Deadline.after(1.0, clock), token)
