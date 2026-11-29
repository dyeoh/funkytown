"""Closed-loop movement on the minimap.

``HorizontalWalker`` walks to an x with HOLD / PULSE / SETTLE over a
``PositionSource`` and a ``KeyActuator``; ``sim.SimPlayer`` is the physics
fake both ports can be swapped for in tests; ``calibrate.measure_walk``
measures a class's ``WalkTuning.stop_s`` in game.
"""

from .types import KeyActuator, PositionSample, PositionSource, WalkModel, direction_key
from .walker import HorizontalWalker, WalkOutcome, WalkResult, WalkTuning, clamp_target

__all__ = [
    "HorizontalWalker",
    "KeyActuator",
    "PositionSample",
    "PositionSource",
    "WalkModel",
    "WalkOutcome",
    "WalkResult",
    "WalkTuning",
    "clamp_target",
    "direction_key",
]
