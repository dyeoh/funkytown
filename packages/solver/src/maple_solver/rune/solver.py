"""The rune solver: the local network and the rune service, each the other's fallback.

* **Local mode** reads with the network; when there is no model, it asks the service.
* **API mode** asks the service; when it gives fewer than four arrows, the
  network reads a fresh crop, and what the service found is kept when the
  network finds nothing.

The caller passes ``crops``, a function that gives the current rune crop (or
None), and the mode it has read from its settings. Each reader takes its own
crop, as the legacy bot did, so a fallback reads a newer picture. The answer
carries a trail of what happened, in order, for the caller's log. Nothing here
sends input, captures the screen or reads a setting.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, TypeVar

import cv2
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, Clock, Deadline
from numpy.typing import NDArray

from ..loading import ModelSlot
from ..manifest import NoModel
from .api import ApiReading, RuneApiClient
from .network import RuneNetwork

log = get_logger(__name__)

ARROWS_WANTED = 4
MODEL_WAIT_S = 120.0  # a rune that comes while the model is still loading waits this long for it

CropSource = Callable[[], NDArray[Any] | None]


class RuneMode(StrEnum):
    """Which reader answers first."""

    API = "api"
    LOCAL = "local"


class FallbackReason(StrEnum):
    """Why the other reader was asked."""

    API_TOO_FEW = "api_too_few"  # API mode: the service gave fewer than four arrows
    NO_MODEL = "no_model"  # local mode: there is no model


class ModelFailure(StrEnum):
    """Why the network gave no directions."""

    NO_MODEL = "no_model"
    NO_CROP = "no_crop"
    READ_FAILED = "read_failed"  # OpenCV raised while reading


@dataclass(frozen=True)
class Fallback:
    """A step of the trail: the solver turned to the other reader. ``detail`` names the missing model's problem."""

    reason: FallbackReason
    detail: str = ""


@dataclass(frozen=True)
class ModelReading:
    """A step of the trail: what the network read, or why it read nothing."""

    directions: tuple[str, ...]
    failure: ModelFailure | None = None
    detail: str = ""


RuneStep = ApiReading | Fallback | ModelReading
StepListener = Callable[[RuneStep], None]
StepT = TypeVar("StepT", ApiReading, Fallback, ModelReading)


@dataclass(frozen=True)
class RuneAnswer:
    """The directions from left to right (possibly not four, possibly none) and the steps that gave them."""

    directions: tuple[str, ...]
    trail: tuple[RuneStep, ...]


class RuneSolver:
    """Reads rune arrows with the local network and the rune service."""

    def __init__(
        self,
        model: ModelSlot[RuneNetwork],
        api: RuneApiClient,
        *,
        model_wait_s: float = MODEL_WAIT_S,
        clock: Clock = SYSTEM_CLOCK,
    ) -> None:
        self.model = model
        self.api = api
        self._model_wait_s = model_wait_s
        self._clock = clock

    def solve(self, crops: CropSource, *, mode: RuneMode, on_step: StepListener | None = None) -> RuneAnswer:
        """The arrows of the rune on screen now, read in ``mode`` with the other reader as fallback.

        ``on_step`` (optional) hears each step as it happens, before the next crop is taken, so a
        caller's log lines come in the order things happened.
        """
        trail = _Trail(on_step)
        first = self._local_first if mode is RuneMode.LOCAL else self._api_first
        directions = first(crops, trail)
        answer = RuneAnswer(directions, tuple(trail.steps))
        log.info("solver.rune_solved", mode=str(mode), arrow_count=len(directions), steps=_step_names(answer))
        return answer

    def network(self) -> RuneNetwork | NoModel:
        """The network, waiting for its load up to the model wait."""
        return self.model.get(Deadline.after(self._model_wait_s, self._clock))

    def _local_first(self, crops: CropSource, trail: _Trail) -> tuple[str, ...]:
        network = self.network()
        if isinstance(network, NoModel):
            trail.add(Fallback(FallbackReason.NO_MODEL, network.detail))
            return trail.add(self.api.read(crops())).directions
        return trail.add(self._read_network(crops)).directions

    def _api_first(self, crops: CropSource, trail: _Trail) -> tuple[str, ...]:
        api = trail.add(self.api.read(crops()))
        if len(api.directions) >= ARROWS_WANTED:
            return api.directions
        trail.add(Fallback(FallbackReason.API_TOO_FEW))
        reading = trail.add(self._read_network(crops))
        # What the service did find is kept when the network finds nothing,
        # so the caller still sees that a rune is on screen.
        return reading.directions or api.directions

    def _read_network(self, crops: CropSource) -> ModelReading:
        network = self.network()
        if isinstance(network, NoModel):
            return ModelReading((), ModelFailure.NO_MODEL, network.detail)
        crop = crops()
        if crop is None:
            return ModelReading((), ModelFailure.NO_CROP)
        try:
            directions = network.read(crop)
        except cv2.error as error:
            log.warning("solver.rune_read_failed", error=str(error))
            return ModelReading((), ModelFailure.READ_FAILED, str(error))
        return ModelReading(tuple(directions))


class _Trail:
    """The steps of one solve, told to the listener as they are added."""

    def __init__(self, listener: StepListener | None) -> None:
        self.steps: list[RuneStep] = []
        self._listener = listener

    def add(self, step: StepT) -> StepT:
        self.steps.append(step)
        if self._listener is not None:
            self._listener(step)
        return step


def _step_names(answer: RuneAnswer) -> list[str]:
    """The trail as short words for the log, e.g. ``['api:timeout', 'api_too_few', 'model']``."""
    names: list[str] = []
    for step in answer.trail:
        if isinstance(step, Fallback):
            names.append(str(step.reason))
            continue
        source = "api" if isinstance(step, ApiReading) else "model"
        names.append(source if step.failure is None else f"{source}:{step.failure}")
    return names
