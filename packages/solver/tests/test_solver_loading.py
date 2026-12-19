"""ModelSlot: one load, in the background or on first use; a failed load is NoModel and is not retried."""

from __future__ import annotations

import threading

import pytest
from maple_core.timing import Deadline, FakeClock
from maple_solver.loading import ModelSlot, describe
from maple_solver.manifest import ModelError, ModelFault, NoModel

WAIT_S = 5.0


class _Loads:
    """A load function that counts its calls and can be held until released."""

    def __init__(self, result=None, error: BaseException | None = None, *, hold: bool = False):
        self.calls = 0
        self.result = result if result is not None else object()
        self.error = error
        self.started = threading.Event()
        self.release = threading.Event()
        if not hold:
            self.release.set()

    def __call__(self):
        self.calls += 1
        self.started.set()
        self.release.wait(WAIT_S)
        if self.error is not None:
            raise self.error
        return self.result


def _deadline() -> Deadline:
    return Deadline.after(WAIT_S)


def test_preload_loads_once_on_a_named_daemon_thread():
    loads = _Loads()
    slot = ModelSlot("rune", loads)
    assert slot.loaded() is None
    thread = slot.preload()
    assert thread.name == "rune-model-load"
    assert thread.daemon is True
    thread.join(WAIT_S)
    assert not thread.is_alive()
    assert slot.loaded() is loads.result
    assert slot.get(_deadline()) is loads.result
    assert loads.calls == 1


def test_without_preload_the_first_caller_loads():
    loads = _Loads()
    slot = ModelSlot("rune", loads)
    assert slot.get(_deadline()) is loads.result
    assert slot.get(_deadline()) is loads.result
    assert loads.calls == 1


def test_two_callers_at_once_get_the_one_model():
    loads = _Loads(hold=True)
    slot = ModelSlot("rune", loads)
    got = []
    callers = [threading.Thread(target=lambda: got.append(slot.get(_deadline()))) for _ in range(2)]
    for caller in callers:
        caller.start()
    assert loads.started.wait(WAIT_S)
    loads.release.set()
    for caller in callers:
        caller.join(WAIT_S)
    assert loads.calls == 1
    assert got == [loads.result, loads.result]


def test_a_caller_that_stops_waiting_gets_loading_and_a_later_call_gets_the_model():
    loads = _Loads(hold=True)
    slot = ModelSlot("rune", loads)
    thread = slot.preload()
    assert loads.started.wait(WAIT_S)
    waiting = slot.get(Deadline.after(0.0))
    assert isinstance(waiting, NoModel)
    assert waiting.fault is ModelFault.LOADING
    loads.release.set()
    thread.join(WAIT_S)
    assert slot.get(_deadline()) is loads.result


def test_a_load_that_raises_a_model_error_is_no_model_with_its_fault_and_is_not_retried():
    loads = _Loads(error=ModelError(ModelFault.LFS_POINTER, "model file x is a Git LFS pointer"))
    heard = []
    slot = ModelSlot("rune", loads, on_load=lambda result, load_s: heard.append((result, load_s)))
    first = slot.get(_deadline())
    assert first == NoModel("rune", ModelFault.LFS_POINTER, "model file x is a Git LFS pointer")
    assert slot.get(_deadline()) is first
    assert loads.calls == 1
    assert heard == [(first, heard[0][1])]


def test_a_load_that_raises_anything_else_is_unreadable_never_a_crash():
    slot = ModelSlot("rune", _Loads(error=RuntimeError("")))
    result = slot.get(_deadline())
    assert isinstance(result, NoModel)
    assert result.fault is ModelFault.UNREADABLE
    assert result.detail == "RuntimeError"


def test_on_load_hears_the_model_and_the_time_the_load_took():
    clock = FakeClock()
    heard = []

    def load():
        clock.advance(2.5)
        return "model"

    slot = ModelSlot("rune", load, on_load=lambda result, load_s: heard.append((result, load_s)), clock=clock)
    assert slot.get(Deadline.after(WAIT_S)) == "model"
    assert heard == [("model", 2.5)]


@pytest.mark.parametrize(
    ("error", "text"),
    [(ValueError("  bad  "), "bad"), (KeyError(), "KeyError"), (OSError(""), "OSError")],
)
def test_describe_gives_the_message_or_the_type(error, text):
    assert describe(error) == text
