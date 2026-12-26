"""What the agent has seen, from its events and from its log, put together."""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from maple_core.logging import FILE_BACKUPS

US_PER_MS = 1000
SEEN, ENDED = "watch.seen", "watch.sighting_ended"


@dataclass(frozen=True, slots=True)
class AgentSighting:
    """One appearance of something, as the agent told it. ``until`` is when it was last seen."""

    what: str
    at: datetime
    until: datetime
    frame_seq: int | None = None
    score: float | None = None
    in_events: bool = False
    in_log: bool = False


def whole_ms(at: datetime) -> datetime:
    """``at`` cut to milliseconds, as the agent's log writes it."""
    return at - timedelta(microseconds=at.microsecond % US_PER_MS)


@dataclass
class AgentLog:
    """The agent's JSON log from ``since`` on, with the older files it was rolled into. A damaged line is counted."""

    file: Path
    since: datetime
    damaged: int = 0
    records: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    def read(self) -> None:
        """Read it all, oldest first. Files that are not there are none."""
        older = [self.file.with_name(f"{self.file.name}.{number}") for number in range(FILE_BACKUPS, 0, -1)]
        for path in (*older, self.file):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            self.records.extend(self._of(text))

    def _of(self, text: str) -> Iterator[dict[str, Any]]:
        for line in text.splitlines():
            try:
                record: Any = json.loads(line)
                if _moment(record["timestamp"]) >= self.since:
                    yield record
            except (ValueError, KeyError, TypeError):
                self.damaged += 1

    def sightings(self, alive_until: datetime) -> list[AgentSighting]:
        """The ``watch.seen`` lines, each with its end. One without an end was still there at ``alive_until``."""
        lasted: dict[tuple[object, object], float] = {}
        for record in self.records:
            if record.get("event") == ENDED and isinstance(record.get("lasted_s"), (int, float)):
                lasted[_name(record)] = float(record["lasted_s"])
        found: list[AgentSighting] = []
        for record in self.records:
            if record.get("event") != SEEN:
                continue
            try:
                found.append(_sighting(record, lasted.get(_name(record)), alive_until))
            except (ValueError, KeyError, TypeError, OverflowError):
                self.damaged += 1
        return found


def _moment(text: str) -> datetime:
    """A time with its offset; ``ValueError`` for one without."""
    at = datetime.fromisoformat(text)
    if at.tzinfo is None:
        raise ValueError("a time without an offset")
    return at


def _name(record: dict[str, Any]) -> tuple[object, object]:
    return str(record.get("watcher")), str(record.get("number"))


def _sighting(record: dict[str, Any], lasted_s: float | None, alive_until: datetime) -> AgentSighting:
    at, seq, score = _moment(record["seen_at"]), record.get("frame_seq"), record.get("score")
    return AgentSighting(
        what=str(record["what"]),
        at=at,
        until=max(at, alive_until) if lasted_s is None else at + timedelta(seconds=lasted_s),
        frame_seq=seq if isinstance(seq, int) else None,
        score=float(score) if isinstance(score, (int, float)) and math.isfinite(score) else None,
        in_log=True,
    )


def together(events: Iterable[AgentSighting], logged: Iterable[AgentSighting]) -> list[AgentSighting]:
    """Every sighting once, oldest first, with where it was told. Its end is known from the log only."""
    found: dict[tuple[str, datetime], AgentSighting] = {}
    for sighting in (*events, *logged):
        key = (sighting.what, sighting.at)
        known = found.get(key, sighting)
        found[key] = replace(
            known,
            until=max(known.until, sighting.until),
            in_events=known.in_events or sighting.in_events,
            in_log=known.in_log or sighting.in_log,
        )
    return sorted(found.values(), key=lambda sighting: sighting.at)
