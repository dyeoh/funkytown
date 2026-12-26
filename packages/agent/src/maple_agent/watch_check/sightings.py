"""What the agent has seen, from its events and from its log, put together."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ..api.handlers import WITHHELD_FIELDS

US_PER_MS = 1000
SEEN = "watch.seen"
NOT_SERVED = WITHHELD_FIELDS | {"data_folder"}  # the status page asks nobody for a password: no token, no user's name
MAX_LOG_BYTES = 1024 * 1024


@dataclass(frozen=True, slots=True)
class AgentSighting:
    """One appearance of something, as the agent told it."""

    what: str
    at: datetime
    frame_seq: int | None = None
    score: float | None = None
    in_events: bool = False
    in_log: bool = False


def whole_ms(at: datetime) -> datetime:
    """``at`` cut to milliseconds, as the agent's log writes it."""
    return at - timedelta(microseconds=at.microsecond % US_PER_MS)


def log_records(file: Path, since: datetime) -> Iterator[dict[str, Any]]:
    """The records of the agent's JSON log from ``since`` on, with those of the file before it when there is one."""
    for path in (file.with_name(f"{file.name}.1"), file):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            record = _record(line)
            if record is not None and datetime.fromisoformat(record["timestamp"]) >= since:
                yield record


def _record(line: str) -> dict[str, Any] | None:
    try:
        record: Any = json.loads(line)
        datetime.fromisoformat(record["timestamp"])
    except (ValueError, KeyError, TypeError):  # the line that is being written, or no line of ours
        return None
    return record


def seen_in_log(records: Iterable[dict[str, Any]]) -> list[AgentSighting]:
    """The ``watch.seen`` lines."""
    return [
        AgentSighting(
            what=str(record["what"]),
            at=datetime.fromisoformat(record["seen_at"]),
            frame_seq=record.get("frame_seq"),
            score=record.get("score"),
            in_log=True,
        )
        for record in records
        if record.get("event") == SEEN
    ]


def together(events: Iterable[AgentSighting], logged: Iterable[AgentSighting]) -> list[AgentSighting]:
    """Every sighting once, oldest first, with where it was told."""
    found: dict[tuple[str, datetime], AgentSighting] = {}
    for sighting in (*events, *logged):
        key = (sighting.what, sighting.at)
        known = found.get(key, sighting)
        found[key] = replace(
            known,
            in_events=known.in_events or sighting.in_events,
            in_log=known.in_log or sighting.in_log,
        )
    return sorted(found.values(), key=lambda sighting: sighting.at)


def servable_log(records: Iterable[dict[str, Any]], max_bytes: int = MAX_LOG_BYTES) -> str:
    """The records as text for the status page: the newest ``max_bytes``, without what must not be shown."""
    lines = [
        json.dumps({name: value for name, value in record.items() if name not in NOT_SERVED}) for record in records
    ]
    kept: list[str] = []
    size = 0
    for line in reversed(lines):
        size += len(line) + 1
        if size > max_bytes:
            break
        kept.append(line)
    return "".join(f"{line}\n" for line in reversed(kept))
