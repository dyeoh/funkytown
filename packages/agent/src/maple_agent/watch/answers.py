"""The bot thread's answer to a sighting while the agent only watches: an event and a log line.

Nothing is pressed and no state is entered: ``lie_detector``, ``reviving`` and the like mean that the
agent is doing something about it. Acting comes with part 7 of ``docs/plans/agent.md``, which puts
its own steps in the place of these.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType

from maple_contracts.api.v1 import Alert, AlertSeverity, LieDetectorDetected, RuneDetected
from maple_contracts.common import ClientBox
from maple_core.bus import EventBus
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, Clock

from ..control.surface import utc_now
from ..runtime.lanes import Intent
from ..runtime.steps import Act, StepContext
from .sights import Sighting, Sightings, What
from .watchers import WATCHERS_FAILED

log = get_logger(__name__)

MS_PER_S = 1000.0
SCORE_DIGITS = 3
LIE_DETECTORS = frozenset({What.CLICKER, What.CAPTCHA, What.FIGURE, What.VIOLETTA})


@dataclass(frozen=True, slots=True)
class AlertText:
    """What an alert says. Its code is the sight's name."""

    severity: AlertSeverity
    message: str


ALERTS = MappingProxyType(  # for everything that is not one of LIE_DETECTORS
    {
        # A rune is a RuneDetected, which needs a place. The look gives none without one; this is for all the same.
        What.RUNE: AlertText(AlertSeverity.INFO, "A rune is on the minimap, but not known where"),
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

    def __init__(
        self,
        watchers: Iterable[str],
        bus: EventBus,
        now: Callable[[], datetime] = utc_now,
        clock: Clock = SYSTEM_CLOCK,
    ) -> None:
        self._bus = bus
        self._now = now
        self._clock = clock
        self._answered = dict.fromkeys(watchers, 0)

    def answered(self, watcher: str) -> int:
        """The number of the watcher's last sighting that was answered. From any thread.

        The dictionary's keys never change, the bot thread alone writes, and it replaces one whole
        number by a higher one: a reader gets the old one or the new one. With the old one it hands
        in once more what ``answer`` then knows already.
        """
        return self._answered[watcher]

    def acts(self) -> dict[str, Act]:
        """Who answers which intent, for the bot loop."""
        return {**dict.fromkeys(self._answered, self.answer), WATCHERS_FAILED: self.watchers_failed}

    def answer(self, intent: Intent, step: StepContext) -> None:
        """Say what was seen, in order. That goes out before the first tick: a pause or a stop must not swallow it."""
        detail = intent.detail
        if not isinstance(detail, Sightings):
            raise TypeError(f"the intent {intent.name!r} carries no sightings")
        for sighting in detail.items:
            if sighting.number > self._answered[sighting.watcher]:
                self._say(sighting)
        step.tick()

    def watchers_failed(self, _intent: Intent, step: StepContext) -> None:
        """The watcher thread has died, and says so once: nobody looks any more."""
        message = "The watchers have stopped: the agent sees nothing"
        self._bus.publish(Alert(ts=self._now(), severity=AlertSeverity.CRITICAL, code=WATCHERS_FAILED, message=message))
        log.critical("watch.nobody_looks")
        step.tick()

    def _say(self, sighting: Sighting) -> None:
        """The event, then the note that it is out, then the line: whatever fails, no event goes out twice."""
        try:
            self._bus.publish(event_of(sighting))
        except Exception:
            log.exception("watch.event_failed", watcher=sighting.watcher, number=sighting.number)
        self._answered[sighting.watcher] = sighting.number
        sight = sighting.sight
        left, top, right, bottom = _sides(sight.box)
        log.info(
            "watch.seen",
            watcher=sighting.watcher,
            what=sight.what.value,
            number=sighting.number,
            frame_seq=sighting.frame_seq,
            seen_at=sighting.seen_at.isoformat(timespec="milliseconds"),
            answered_ms=round((self._clock.now() - sighting.at_s) * MS_PER_S, 1),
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
    return None if score is None or not math.isfinite(score) else round(float(score), SCORE_DIGITS)


def _event_score(sighting: Sighting) -> float | None:
    """The score as the contract takes it: finite and not negative. Any other is a detector's fault, and is said."""
    score = sighting.sight.score
    if score is None or (math.isfinite(score) and score >= 0):
        return _rounded(score)
    log.warning("watch.score_invalid", watcher=sighting.watcher, number=sighting.number, score=repr(score))
    return None


def event_of(sighting: Sighting) -> RuneDetected | LieDetectorDetected | Alert:
    """The contract's event for a sighting, with the time it was seen, its frame and its score.

    There is one for every ``What``, with a place and without.
    """
    sight, at = sighting.sight, sighting.seen_at
    seq, score = sighting.frame_seq, _event_score(sighting)
    if sight.what in LIE_DETECTORS:
        return LieDetectorDetected(ts=at, variant=sight.what.value, window=sight.box, frame_seq=seq, score=score)
    if sight.what is What.RUNE and sight.centre is not None:
        return RuneDetected(ts=at, position=sight.centre, frame_seq=seq, score=score)
    said = ALERTS[sight.what]
    return Alert(ts=at, severity=said.severity, code=sight.what.value, message=said.message, frame_seq=seq, score=score)
