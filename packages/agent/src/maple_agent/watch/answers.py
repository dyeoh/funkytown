"""The bot thread's answer to a sighting while the agent only watches: an event and a log line.

Nothing is pressed and no state is entered: ``lie_detector``, ``reviving`` and the like mean that the
agent is doing something about it. Acting comes with part 7 of ``docs/plans/agent.md``, which puts
its own steps in the place of these.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType

from maple_contracts.api.v1 import Alert, AlertSeverity, LieDetectorDetected, RuneDetected
from maple_contracts.common import ClientBox
from maple_core.bus import EventBus
from maple_core.logging import get_logger

from ..control.surface import utc_now
from ..runtime.lanes import Intent
from ..runtime.steps import Act, StepContext
from .sights import Sighting, What

log = get_logger(__name__)

MS_PER_S = 1000.0
SCORE_DIGITS = 3
LIE_DETECTORS = frozenset({What.CLICKER, What.CAPTCHA, What.FIGURE, What.VIOLETTA})


@dataclass(frozen=True, slots=True)
class AlertText:
    """What an alert says. Its code is the sight's name."""

    severity: AlertSeverity
    message: str


ALERTS = MappingProxyType(
    {
        # CRITICAL is the siren. Of these legacy sounds it for the jail only: it answers the others itself.
        What.ROOM_OF_TRUTH: AlertText(AlertSeverity.CRITICAL, "The character is in the Room of Truth"),
        What.DEATH: AlertText(AlertSeverity.WARNING, "The character is dead"),
        What.MAX_MESO: AlertText(AlertSeverity.INFO, "No more mesos can be earned today"),
        What.CLIENT_ERROR: AlertText(AlertSeverity.WARNING, "The game client shows an error box"),
        What.DISCONNECTED: AlertText(AlertSeverity.WARNING, "The game says that it was disconnected"),
        What.LOGIN_SCREEN: AlertText(AlertSeverity.WARNING, "The game is at its login screen"),
    }
)


class SightingAnswers:
    """Answers every watcher's intent, on the bot thread. Each sighting once, however often it is handed in."""

    def __init__(self, watchers: Iterable[str], bus: EventBus, now: Callable[[], datetime] = utc_now) -> None:
        self._bus = bus
        self._now = now
        self._answered = dict.fromkeys(watchers, 0)  # written by the bot thread alone

    def answered(self, watcher: str) -> int:
        """The number of the watcher's last sighting that was answered. From any thread."""
        return self._answered[watcher]

    def acts(self) -> dict[str, Act]:
        """Who answers which intent, for the bot loop."""
        return dict.fromkeys(self._answered, self.answer)

    def answer(self, intent: Intent, step: StepContext) -> None:
        """Say what was seen. The event goes out before the first tick: a pause or a stop must not swallow it."""
        sighting = intent.detail
        if not isinstance(sighting, Sighting):
            raise TypeError(f"the intent {intent.name!r} carries no sighting")
        if sighting.number > self._answered[sighting.watcher]:
            self._say(sighting)
            self._answered[sighting.watcher] = sighting.number
        step.tick()

    def _say(self, sighting: Sighting) -> None:
        self._bus.publish(event_of(sighting))
        sight = sighting.sight
        left, top, right, bottom = _sides(sight.box)
        log.info(
            "watch.seen",
            watcher=sighting.watcher,
            what=sight.what.value,
            number=sighting.number,
            frame_seq=sighting.frame_seq,
            seen_at=sighting.seen_at.isoformat(timespec="milliseconds"),
            answered_ms=round((self._now() - sighting.seen_at).total_seconds() * MS_PER_S, 1),
            score=_rounded(sight.score),
            text_score=_rounded(sight.text_score),
            tilt_deg=sight.tilt_deg,
            left_px=left,
            top_px=top,
            right_px=right,
            bottom_px=bottom,
            text=sight.text or None,
        )


def _sides(box: ClientBox | None) -> tuple[int, int, int, int] | tuple[None, None, None, None]:
    return (None, None, None, None) if box is None else (box.x1, box.y1, box.x2, box.y2)


def _rounded(score: float | None) -> float | None:
    return None if score is None else round(score, SCORE_DIGITS)


def event_of(sighting: Sighting) -> RuneDetected | LieDetectorDetected | Alert:
    """The contract's event for a sighting, with the time it was seen, its frame and its score."""
    sight, at = sighting.sight, sighting.seen_at
    seq, score = sighting.frame_seq, _rounded(sight.score)
    if sight.what is What.RUNE and sight.centre is not None:
        return RuneDetected(ts=at, position=sight.centre, frame_seq=seq, score=score)
    if sight.what in LIE_DETECTORS:
        return LieDetectorDetected(ts=at, variant=sight.what.value, window=sight.box, frame_seq=seq, score=score)
    said = ALERTS[sight.what]
    return Alert(ts=at, severity=said.severity, code=sight.what.value, message=said.message, frame_seq=seq, score=score)
