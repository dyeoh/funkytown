"""M1's criteria (``docs/plans/agent.md``), each with its number. The numbers are proposed; the owner has the word."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from enum import StrEnum

from maple_vision.capture.stats import P50, percentile

from ..settings import WatchersSection
from .compare import LIE_DETECTORS, Comparison
from .record import P5, Record

WHOLE_MINUTES = 60.0
MIN_WINDOWS = 6  # finished minutes that a rate must rest on: the lowest of fewer is no 5th percentile
FARMING_SHARE = 0.8  # of the looks at the legacy bot
AGENT_RATE_SHARE = 0.9  # of legacy's rate in the same time: both capture the same window
AGENT_AGE_MS = 100.0  # 95th percentile of an ordinary minute; the budget of a Lie Detector is 1.5 s
LEGACY_MEDIAN_SHARE = 0.95  # an hour's median against the 15 minutes before it, without an agent: 0.96 to 1.04
LEGACY_P5_SHARE = 0.8  # and the hour's 5th percentile: 0.85 and more in 19 hours of 20


class Result(StrEnum):
    """What came of one criterion, or of all of them."""

    PASS = "pass"  # noqa: S105 (a verdict)
    FAIL = "fail"
    NOT_EXERCISED = "not_exercised"  # nothing happened that could have shown it


@dataclass(frozen=True, slots=True)
class Criterion:
    """One criterion with its result, in words a person can judge."""

    name: str
    wants: str
    result: Result
    found: str

    def as_json(self) -> dict[str, str]:
        """Its line in the summary."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class Evidence:
    """What is judged."""

    complete: bool
    minutes: float
    comparisons: Sequence[Comparison]
    record: Record
    legacy_before: Sequence[float]  # images a second of the minutes before the agent began
    legacy_during: Sequence[float]
    told: Sequence[bool]  # for each sighting since the agent's events were listened to: whether it was an event


def _result(*, passed: bool) -> Result:
    return Result.PASS if passed else Result.FAIL


def _seen_too(name: str, what: str, comparisons: Iterable[Comparison]) -> Criterion:
    """Everything legacy logged was also seen by the agent."""
    kinds = list(comparisons)
    logged, matched = sum(kind.legacy_count for kind in kinds), sum(len(kind.matched) for kind in kinds)
    missed = [kind.kind for kind in kinds if kind.only_legacy]
    result = Result.NOT_EXERCISED if logged == 0 else _result(passed=matched == logged)
    found = f"{matched} of {logged}" + (f"; missed: {', '.join(missed)}" if missed else "")
    return Criterion(name, f"every {what} of the legacy log is also in the agent's events", result, found)


def _too_few(minutes: int) -> str:
    return f"{minutes} finished minutes, and {MIN_WINDOWS} are needed"


def _told(told: Sequence[bool]) -> Criterion:
    wants = "every sighting in the agent's log was also an event, from when the events were listened to"
    if not told:
        return Criterion("events", wants, Result.NOT_EXERCISED, "nothing was seen")
    return Criterion("events", wants, _result(passed=all(told)), f"{sum(told)} of {len(told)}")


def _length(evidence: Evidence) -> Criterion:
    share, minutes = evidence.record.farming_share, evidence.minutes
    wants = f"{WHOLE_MINUTES:.0f} minutes to the end, the legacy bot farming in {FARMING_SHARE:.0%} of them"
    found = f"{minutes:.1f} minutes, farming in {share:.0%}"
    if not evidence.complete:
        return Criterion("length", wants, Result.FAIL, f"{found}; it was cut short")
    long_enough = minutes >= WHOLE_MINUTES and share >= FARMING_SHARE
    return Criterion("length", wants, Result.PASS if long_enough else Result.NOT_EXERCISED, found)


def _agent_capture(evidence: Evidence) -> Criterion:
    windows = evidence.record.agent_windows
    wants = (
        f"at least {AGENT_RATE_SHARE:.0%} of legacy's rate in the same time, "
        f"95% of the frames under {AGENT_AGE_MS:.0f} ms old"
    )
    count = min(len(windows), len(evidence.legacy_during))
    if count < MIN_WINDOWS:
        return Criterion("agent_capture", wants, Result.NOT_EXERCISED, _too_few(count))
    rate = percentile([window.fps for window in windows], P50)
    age = percentile([window.p95_latency_ms for window in windows], P50)
    legacy = percentile(list(evidence.legacy_during), P50)
    passed = rate >= AGENT_RATE_SHARE * legacy and rate > 0 and age < AGENT_AGE_MS
    found = f"{rate:.1f} images a second against {legacy:.1f}, frames {age:.1f} ms old"
    return Criterion("agent_capture", wants, _result(passed=passed), found)


def _legacy_capture(evidence: Evidence) -> Criterion:
    wants = (
        f"the median at least {LEGACY_MEDIAN_SHARE:.0%} of the median before, "
        f"the 5th percentile at least {LEGACY_P5_SHARE:.0%} of it"
    )
    before, during = list(evidence.legacy_before), list(evidence.legacy_during)
    if not before or len(during) < MIN_WINDOWS:
        return Criterion("legacy_capture", wants, Result.NOT_EXERCISED, _too_few(len(during)))
    usual, now, low = percentile(before, P50), percentile(during, P50), percentile(during, P5)
    passed = now >= LEGACY_MEDIAN_SHARE * usual and low >= LEGACY_P5_SHARE * usual
    found = f"median {now:.1f} after {usual:.1f}, 5th percentile {low:.1f}, over {len(during)} minutes"
    return Criterion("legacy_capture", wants, _result(passed=passed), found)


def _no_input(record: Record) -> Criterion:
    wants = "the backend that cannot send in every status, and nothing even tried"
    if record.input_refused is None or not record.input_backends:
        return Criterion("no_input", wants, Result.NOT_EXERCISED, "the agent was never asked")
    found = f"backend {', '.join(sorted(record.input_backends))}, {record.input_refused:.0f} refused"
    return Criterion("no_input", wants, _result(passed=record.sent_nothing and record.input_refused == 0), found)


def _watchers(record: Record) -> Criterion:
    wants = "every watcher looks, with every model"
    if not record.watchers:
        return Criterion("watchers", wants, Result.NOT_EXERCISED, "the agent was never asked")
    unused = set(WatchersSection.model_fields) - set(record.watchers)  # switched off in the settings
    off = sorted({name for _, names in record.watchers_off for name in names} | set(record.models_missing) | unused)
    found = f"{len(record.watchers)} watchers" + (f"; off or missing at times: {', '.join(off)}" if off else "")
    return Criterion("watchers", wants, _result(passed=not off), found)


def judge(evidence: Evidence) -> tuple[Criterion, ...]:
    """Every criterion of M1."""
    by_kind = {comparison.kind: comparison for comparison in evidence.comparisons}
    detectors = [comparison for kind, comparison in by_kind.items() if kind in LIE_DETECTORS]
    others = [comparison for kind, comparison in by_kind.items() if kind not in LIE_DETECTORS and kind != "rune"]
    return (
        _length(evidence),
        _seen_too("runes", "rune", [by_kind["rune"]]),
        _seen_too("lie_detectors", "Lie Detector", detectors),
        _seen_too("other_sightings", "death, max meso, jail and lost game", others),
        _told(evidence.told),
        _agent_capture(evidence),
        _no_input(evidence.record),
        _legacy_capture(evidence),
        _watchers(evidence.record),
    )


def verdict(criteria: Iterable[Criterion]) -> Result:
    """All together: one failure fails it, and what was not exercised is no pass."""
    results = {criterion.result for criterion in criteria}
    if Result.FAIL in results:
        return Result.FAIL
    return Result.NOT_EXERCISED if Result.NOT_EXERCISED in results else Result.PASS
