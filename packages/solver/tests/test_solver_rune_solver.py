"""Which reader answers: local mode, API mode, each with the other as fallback, and the trail of steps."""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_solver.loading import ModelSlot
from maple_solver.manifest import ModelError, ModelFault
from maple_solver.rune import solver as solver_module
from maple_solver.rune.api import ApiFailure, ApiReading
from maple_solver.rune.solver import (
    ARROWS_WANTED,
    Fallback,
    FallbackReason,
    ModelFailure,
    ModelReading,
    RuneAnswer,
    RuneMode,
    RuneSolver,
)

FOUR = ("up", "down", "left", "right")
API_FOUR = ("left",) * 4
CROP_SHAPE = (228, 576, 3)


class _Network:
    def __init__(self, arrows=FOUR, error: Exception | None = None):
        self.arrows = list(arrows)
        self.error = error
        self.crops = []

    def read(self, crop):
        self.crops.append(crop)
        if self.error is not None:
            raise self.error
        return self.arrows


class _Api:
    def __init__(self, reading: ApiReading):
        self.reading = reading
        self.crops = []

    def read(self, crop):
        self.crops.append(crop)
        return self.reading


class _Crops:
    """The current crop, a new one on every call (as the capture would give)."""

    def __init__(self, *, none: bool = False):
        self.calls = 0
        self.none = none

    def __call__(self):
        self.calls += 1
        if self.none:
            return None
        return np.full(CROP_SHAPE, self.calls, np.uint8)


def _solver(network, api_reading: ApiReading):
    def load():
        if network is None:
            raise ModelError(ModelFault.MISSING, "model file rune.onnx is missing")
        return network

    api = _Api(api_reading)
    return RuneSolver(ModelSlot("rune", load), api, clock=FakeClock()), api


def test_four_arrows_are_wanted():
    assert ARROWS_WANTED == 4


def test_local_mode_reads_with_the_network():
    network = _Network()
    solver, api = _solver(network, ApiReading(API_FOUR))
    crops = _Crops()
    answer = solver.solve(crops, mode=RuneMode.LOCAL)
    assert answer == RuneAnswer(FOUR, (ModelReading(FOUR),))
    assert api.crops == []
    assert crops.calls == 1


def test_local_mode_keeps_a_short_reading_and_does_not_ask_the_api():
    solver, api = _solver(_Network(arrows=("up", "down")), ApiReading(API_FOUR))
    assert solver.solve(_Crops(), mode=RuneMode.LOCAL).directions == ("up", "down")
    assert api.crops == []


def test_local_mode_without_a_model_asks_the_api_and_says_why():
    solver, api = _solver(None, ApiReading(API_FOUR))
    answer = solver.solve(_Crops(), mode=RuneMode.LOCAL)
    assert answer.directions == API_FOUR
    assert answer.trail == (
        Fallback(FallbackReason.NO_MODEL, "model file rune.onnx is missing"),
        ApiReading(API_FOUR),
    )
    assert len(api.crops) == 1


def test_api_mode_takes_the_services_answer():
    network = _Network()
    solver, _api = _solver(network, ApiReading(API_FOUR))
    answer = solver.solve(_Crops(), mode=RuneMode.API)
    assert answer == RuneAnswer(API_FOUR, (ApiReading(API_FOUR),))
    assert network.crops == []


def test_api_mode_falls_back_to_the_network_on_a_fresh_crop():
    network = _Network()
    timeout = ApiReading((), ApiFailure.TIMEOUT)
    solver, api = _solver(network, timeout)
    crops = _Crops()
    answer = solver.solve(crops, mode=RuneMode.API)
    assert answer == RuneAnswer(FOUR, (timeout, Fallback(FallbackReason.API_TOO_FEW), ModelReading(FOUR)))
    assert crops.calls == 2
    assert api.crops[0][0, 0, 0] == 1
    assert network.crops[0][0, 0, 0] == 2


def test_api_mode_falls_back_when_the_service_finds_too_few():
    solver, _api = _solver(_Network(), ApiReading(("left", "up")))
    assert solver.solve(_Crops(), mode=RuneMode.API).directions == FOUR


def test_api_mode_keeps_the_services_few_arrows_when_the_network_finds_none():
    solver, _api = _solver(_Network(arrows=()), ApiReading(("left", "up")))
    assert solver.solve(_Crops(), mode=RuneMode.API).directions == ("left", "up")


def test_api_mode_keeps_the_services_few_arrows_without_a_model():
    solver, _api = _solver(None, ApiReading(("left", "up")))
    crops = _Crops()
    answer = solver.solve(crops, mode=RuneMode.API)
    assert answer.directions == ("left", "up")
    assert answer.trail[-1] == ModelReading((), ModelFailure.NO_MODEL, "model file rune.onnx is missing")
    assert crops.calls == 1  # no crop is taken for a model that is not there


def test_api_mode_with_no_service_and_no_model_gives_nothing():
    solver, api = _solver(None, ApiReading((), ApiFailure.CONNECTION_FAILED))
    assert solver.solve(_Crops(), mode=RuneMode.API).directions == ()
    assert len(api.crops) == 1


def test_no_crop_gives_nothing_and_the_network_is_not_asked():
    network = _Network()
    solver, _api = _solver(network, ApiReading(()))
    answer = solver.solve(_Crops(none=True), mode=RuneMode.LOCAL)
    assert answer == RuneAnswer((), (ModelReading((), ModelFailure.NO_CROP),))
    assert network.crops == []


def test_a_network_that_fails_while_reading_gives_nothing_with_the_error():
    solver, _api = _solver(_Network(error=cv2.error("forward failed")), ApiReading(()))
    answer = solver.solve(_Crops(), mode=RuneMode.LOCAL)
    assert answer.directions == ()
    assert answer.trail[0].failure is ModelFailure.READ_FAILED
    assert "forward failed" in answer.trail[0].detail


def test_other_errors_while_reading_are_not_caught_as_in_legacy():
    solver, _api = _solver(_Network(error=ValueError("bad anchors")), ApiReading(()))
    with pytest.raises(ValueError, match="bad anchors"):
        solver.solve(_Crops(), mode=RuneMode.LOCAL)


def test_a_model_still_loading_after_the_wait_counts_as_no_model():
    loading = ModelSlot("rune", lambda: _Network())
    assert loading._lock.acquire()  # someone else is loading
    try:
        solver = RuneSolver(loading, _Api(ApiReading(API_FOUR)), model_wait_s=0.0)
        answer = solver.solve(_Crops(), mode=RuneMode.LOCAL)
    finally:
        loading._lock.release()
    assert answer.directions == API_FOUR
    assert answer.trail[0].reason is FallbackReason.NO_MODEL
    assert "still loading" in answer.trail[0].detail


def test_the_network_is_shared_with_the_caller():
    network = _Network()
    solver, _api = _solver(network, ApiReading(()))
    assert solver.network() is network


def test_each_step_is_heard_as_it_happens_before_the_next_crop_is_taken():
    events = []
    network = _Network()
    solver, _api = _solver(network, ApiReading(("up",)))

    def crops():
        events.append("crop")
        return np.zeros(CROP_SHAPE, np.uint8)

    answer = solver.solve(crops, mode=RuneMode.API, on_step=lambda step: events.append(type(step).__name__))
    assert events == ["crop", "ApiReading", "Fallback", "crop", "ModelReading"]
    assert answer.directions == FOUR


def test_a_missing_model_is_heard_before_the_api_is_asked():
    events = []
    solver, _api = _solver(None, ApiReading(API_FOUR))

    def crops():
        events.append("crop")
        return np.zeros(CROP_SHAPE, np.uint8)

    solver.solve(crops, mode=RuneMode.LOCAL, on_step=lambda step: events.append(type(step).__name__))
    assert events == ["Fallback", "crop", "ApiReading"]


class _Log:
    def __init__(self):
        self.calls = []

    def info(self, event, **fields):
        self.calls.append(("info", event, fields))

    def warning(self, event, **fields):
        self.calls.append(("warning", event, fields))


def test_a_solve_is_logged_once_with_its_steps(monkeypatch):
    log = _Log()
    monkeypatch.setattr(solver_module, "log", log)
    solver, _api = _solver(_Network(), ApiReading((), ApiFailure.TIMEOUT))
    solver.solve(_Crops(), mode=RuneMode.API)
    assert log.calls == [
        (
            "info",
            "solver.rune_solved",
            {"mode": "api", "arrow_count": 4, "steps": ["api:timeout", "api_too_few", "model"]},
        )
    ]
