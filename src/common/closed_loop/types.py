# Vendored from packages/agent/src/maple_agent/movement/types.py (monorepo port/movement@5859f0f).
# Do not edit here: change it in the monorepo and re-copy.
"""Ports the movement controllers talk through: where the player is, which keys are down.

Positions are minimap pixels (float, sub-pixel allowed), x to the right and
y downwards, so a fall shows up as y increasing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

LEFT_KEY = "left"
RIGHT_KEY = "right"


@dataclass(frozen=True, slots=True)
class PositionSample:
    """One player position read from one captured frame.

    ``seq`` grows by one per captured frame, so a reader can tell a new frame
    from the same frame read twice; ``captured_at`` is the clock time the
    frame was grabbed (not when it was read), so its age is the lag behind
    the game.
    """

    x: float
    y: float
    seq: int
    captured_at: float


class PositionSource(Protocol):
    """Latest player position, or None while the player cannot be found."""

    def latest(self) -> PositionSample | None:
        """The newest sample (non-blocking)."""
        ...


class KeyActuator(Protocol):
    """Holds and releases keys (Interception, SendInput, Hyper-V, or a fake)."""

    def press(self, key: str) -> None:
        """Key down (held until ``release``)."""
        ...

    def release(self, key: str) -> None:
        """Key up."""
        ...


def direction_key(direction: int) -> str:
    """The arrow key for ``direction`` (+1 right, -1 left)."""
    if direction > 0:
        return RIGHT_KEY
    return LEFT_KEY
