"""Adapter: run the closed-loop walker on legacy capture and Interception keys.

Capture publishes ``config.player_sample = (x_px, y_px, seq, captured_at,
minimap_width)`` once per new frame in which the player was found; walk
targets arrive in legacy relative units and are converted to minimap pixels
with that width.
"""

from __future__ import annotations

import os
import random

from src.common import config
from src.common.closed_loop.types import PositionSample, WalkModel
from src.common.closed_loop.walker import HorizontalWalker, WalkOutcome, WalkResult, WalkTuning
from src.common.local_settings import local_settings
from src.common.vkeys import key_down, key_up

SETTING_ENABLED = 'movement.closed_loop_walker'
SETTING_STOP_S = 'movement.stop_s'
# Arrive just inside Adjust's acceptance (components.Adjust._DEAD_BAND = 0.0063
# relative x, i.e. 1.2 px on a 188 px minimap): a looser walker stops where
# Adjust refuses, and Adjust spends its steps on walks that do nothing.
LEGACY_TOL_REL = 0.006

# One per bot session: what walking has learned about this client (reaction
# time, tap speed, stop time) carries over from walk to walk, as a new
# HorizontalWalker is built for each one.
SESSION_MODEL = WalkModel()
_RNG = random.Random()  # human variance in tap lengths (unseeded on purpose)
last_outcome = None  # the most recent WalkOutcome, for callers that need more than a WALK_* code
ENV_WALKER = 'FUNKYTOWN_WALKER'
ENV_CLOSED_LOOP = 'closed_loop'


def enabled() -> bool:
    """True when the trial walker should replace MicroWalker's walk."""
    if os.environ.get(ENV_WALKER, '').strip().lower() == ENV_CLOSED_LOOP:
        return True
    return bool(local_settings.get(SETTING_ENABLED, False))


class CaptureSource:
    """PositionSource over the sample the capture loop publishes."""

    def latest(self) -> PositionSample | None:
        """Newest published sample, or None before the first one."""
        sample = config.player_sample
        if sample is None:
            return None
        x, y, seq, captured_at, _width = sample
        return PositionSample(x, y, seq, captured_at)


class InterceptionKeys:
    """KeyActuator over the legacy Interception helpers."""

    def press(self, key: str) -> None:
        """Key down."""
        key_down(key)

    def release(self, key: str) -> None:
        """Key up."""
        key_up(key)


def _tuning(width: float) -> WalkTuning:
    tol_px = LEGACY_TOL_REL * width
    stop_s = local_settings.get(SETTING_STOP_S)
    if stop_s is None:
        return WalkTuning(tol_px=tol_px)
    return WalkTuning(tol_px=tol_px, stop_s=float(stop_s))


def walk_relative(target_x: float, log=print) -> WalkOutcome | None:
    """Walk to ``target_x`` (legacy relative x); None if capture has no sample yet."""
    sample = config.player_sample
    if sample is None:
        return None
    width = sample[4]
    global last_outcome
    walker = HorizontalWalker(CaptureSource(), InterceptionKeys(), _tuning(width), model=SESSION_MODEL, rng=_RNG)
    outcome = walker.walk(target_x * width)
    last_outcome = outcome
    log(format_outcome(outcome, width))
    return outcome


def format_outcome(outcome: WalkOutcome, width: float) -> str:
    """One log line per walk, for tuning from /logs."""
    error = outcome.error_px
    error_text = 'n/a' if error is None else f'{error:+.1f}px'
    speed = 'n/a' if outcome.speed_px_s is None else f'{outcome.speed_px_s:.0f}px/s'
    coast = 'n/a' if outcome.coast_px is None else f'{outcome.coast_px:.1f}px'
    reaction = 'n/a' if outcome.reaction_s is None else f'{outcome.reaction_s * 1000:.0f}ms'
    return (f'[Walk2] {outcome.result.value} err={error_text} target={outcome.target_x:.1f}/{width:.0f} '
            f'holds={outcome.holds} pulses={outcome.pulses} stalls={outcome.stalls} '
            f'{outcome.elapsed_s * 1000:.0f}ms speed={speed} coast={coast} reaction={reaction}')


def to_legacy_result(result: WalkResult, ok: int, edge: int, stuck: int, failed: int) -> int:
    """Map onto MicroWalker's WALK_* codes. Only ARRIVED is OK: GAVE_UP / TIMEOUT /
    NO_POSITION are FAILED, so Adjust never mistakes a failed walk for a good one."""
    if result is WalkResult.ARRIVED:
        return ok
    if result is WalkResult.EDGE:
        return edge
    if result is WalkResult.STUCK:
        return stuck
    return failed
