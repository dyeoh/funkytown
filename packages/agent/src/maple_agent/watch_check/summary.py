"""``watch_summary.json``: what the check found, for a person at another machine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from maple_contracts.common import BuildStamp

from .compare import Comparison, compare, time_text
from .criteria import Criterion, Evidence, Result, judge, verdict
from .legacy import LegacyLine, LegacyRestart, LogReader, capture_rates
from .record import Record, position_agreement, rates_json
from .served import plain_word
from .sightings import AgentSighting

SCHEMA = 2
RUNNING, COMPLETE, ABORTED = "RUNNING", "COMPLETE", "ABORTED"
SETTLED = timedelta(
    seconds=5
)  # module-state: immutable; at the end: what legacy logs then the agent may not have told before its stop
SECONDS_PER_MINUTE = 60.0


@dataclass
class Findings:
    """Everything the check has found so far."""

    started_at: datetime
    minutes_asked: float
    replayed: bool = False
    outcome: str = RUNNING
    reason: str = ""
    written_at: datetime | None = None
    stamp: BuildStamp | None = None
    agent_commit: str | None = None
    baseline: float = 0.0  # the quiet minute's images a second
    legacy_before: list[float] = field(default_factory=list[float])
    agent_started_at: datetime | None = None
    watching_from: datetime | None = None
    watched_until: datetime | None = None
    watched_s: float | None = None  # by the clock that never jumps; None while it goes on
    agent_exit_code: int | None = None  # None: it did not end by itself
    agent_forced: bool = False
    agent_gone: bool | None = None  # None: there was none
    lines: list[LegacyLine] = field(default_factory=list[LegacyLine])
    lost_lines: int = 0
    failed_readings: int = 0  # of the legacy log
    legacy_restarts: list[LegacyRestart] = field(default_factory=list[LegacyRestart])
    damaged_records: int = 0  # of the agent's log
    damaged_events: int = 0
    log_was_there: bool = True
    lost_events: int = 0
    event_connections: int = 0
    sightings: list[AgentSighting] = field(default_factory=list[AgentSighting])
    record: Record = field(default_factory=Record)

    def take_log(self, logs: LogReader) -> None:
        """What has been read of the legacy log so far."""
        book = logs.book
        self.lines, self.lost_lines = list(book.lines), book.lost
        self.failed_readings, self.legacy_restarts = logs.failed, list(book.restarts)

    @property
    def minutes(self) -> float:
        """How long both ran together."""
        return (self.watched_s or 0.0) / SECONDS_PER_MINUTE

    def watched_lines(self) -> list[LegacyLine]:
        """The legacy lines of the time in which the agent watched."""
        start, end = self.watching_from, self.watched_until or self.written_at
        return [] if start is None or end is None else [x for x in self.lines if start <= x.at <= end - SETTLED]

    def legacy_during(self) -> list[float]:
        """Legacy's images a second in each minute that ended while the agent ran: from its log, or else its status."""
        start, end = self.agent_started_at, self.watched_until or self.written_at
        if start is None or end is None:
            return list(self.record.legacy_status_rates)
        logged = [rate for at, rate in capture_rates(self.lines) if start <= at <= end]
        return logged or list(self.record.legacy_status_rates)

    def comparisons(self) -> tuple[Comparison, ...]:
        """Every kind of sighting, compared."""
        return compare(self.watched_lines(), self.sightings)

    def told(self) -> list[bool]:
        """For each sighting since the agent's events were listened to, whether it was one."""
        start = self.watching_from
        return [] if start is None else [one.in_events for one in self.sightings if one.at >= start]

    def criteria(self) -> tuple[Criterion, ...]:
        """M1's criteria, judged."""
        evidence = Evidence(
            complete=self.outcome == COMPLETE,
            minutes=self.minutes,
            comparisons=self.comparisons(),
            record=self.record,
            legacy_before=self.legacy_before,
            legacy_during=self.legacy_during(),
            told=self.told(),
        )
        return judge(evidence)

    def in_words(self) -> list[str]:
        """The criteria for the window, a line each."""
        if self.agent_started_at is None:
            return []
        criteria = self.criteria()
        lines = [f"  {one.result.value.upper():14} {one.name}: {one.found}" for one in criteria]
        lines += [
            f"the legacy bot was started again between {one.read_last_at:%H:%M} and {one.noticed_at:%H:%M}: "
            "what it logged just before is not compared"
            for one in self.legacy_restarts
        ]
        return [f"verdict: {verdict(criteria).value.upper()}", *lines]


def _time(at: datetime | None) -> str | None:
    return None if at is None else time_text(at)


def _verdict_json(found: Findings) -> dict[str, object]:
    """Nothing is judged before the end."""
    if found.outcome == RUNNING:
        return {"result": None, "criteria": []}
    criteria = found.criteria()
    return {
        "result": verdict(criteria).value,
        "failed": [one.name for one in criteria if one.result is Result.FAIL],
        "not_exercised": [one.name for one in criteria if one.result is Result.NOT_EXERCISED],
        "criteria": [one.as_json() for one in criteria],
    }


def summarize(found: Findings, full_logs: str) -> dict[str, object]:
    """The file's content."""
    record = found.record
    return {
        "schema": SCHEMA,
        "outcome": found.outcome,
        "reason": found.reason,
        "verdict": _verdict_json(found),
        "written_at": _time(found.written_at),
        "build": None if found.stamp is None else found.stamp.model_dump(mode="json", exclude_defaults=True),
        "agent_reported": found.agent_commit,
        "replayed_recording": found.replayed,
        "full_logs": full_logs,
        "started_at": _time(found.started_at),
        "agent_started_at": _time(found.agent_started_at),
        "watched_from": _time(found.watching_from),
        "watched_until": _time(found.watched_until),
        "minutes_asked": found.minutes_asked,
        "minutes_watched": round(found.minutes, 1),
        "sightings": {comparison.kind: comparison.as_json() for comparison in found.comparisons()},
        "legacy": {
            "baseline": found.baseline,
            "capture_rate_before": rates_json(found.legacy_before),
            "capture_rate_during": rates_json(found.legacy_during()),
            "states": {plain_word(state): count for state, count in record.legacy_states.items()},
            "farming_share": round(record.farming_share, 3),
            "watchers_idle_s_highest": max(record.legacy_watchers_idle_s, default=None),
            "log_lines_lost": found.lost_lines,
            "log_readings_failed": found.failed_readings,
            "restarts": [
                {"after": time_text(one.read_last_at), "before": time_text(one.noticed_at)}
                for one in found.legacy_restarts
            ],
        },
        "agent": {
            **record.agent_json(),
            "position_against_legacy": position_agreement(record.positions),
            "events_lost": found.lost_events,
            "event_connections": found.event_connections,
            "damaged_events": found.damaged_events,
            "damaged_log_records": found.damaged_records,
            "exit_code": found.agent_exit_code,
            "ended_by_force": found.agent_forced,
            "gone": found.agent_gone,
        },
        "machine": record.machine_json(),
        "unanswered": dict(record.unanswered),
    }
