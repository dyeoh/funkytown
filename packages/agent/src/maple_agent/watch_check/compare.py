"""The legacy log's sightings beside the agent's, kind by kind.

What belongs together is the table in ``packages/agent/README.md``. The legacy bot looks only while
it farms, so what only the agent has seen is told and is no fault; what only legacy has seen is.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..watch import What, watcher_plans
from .legacy import CAPTURE_LINE, LegacyLine
from .served import clean_line, plain_word
from .sightings import AgentSighting

SHOWN_TEXT = 200


@dataclass(frozen=True, slots=True)
class Rule:
    """One kind of sighting: what the agent calls it, how the legacy line begins, and how far apart they may be.

    The agent's time may lie ``before_s`` ahead of the legacy line and ``after_s`` behind it, and one
    sighting answers one line. With ``while_seen`` the sighting's life counts: the line may come from
    ``after_s`` before its first look until ``before_s`` after the last one that saw it, and several
    lines may share it, because legacy writes one for each try at the same thing.
    """

    kind: str
    whats: tuple[What, ...]
    lines: tuple[str, ...]
    before_s: float
    after_s: float
    while_seen: bool = False


def _gone_s(watcher: str) -> float:
    """How long the watcher takes to believe that a thing is gone."""
    return next(plan.gone_s for plan in watcher_plans() if plan.name == watcher)


def rules() -> tuple[Rule, ...]:
    """The rule of every kind."""
    return (
        # Legacy logs a rune when it stands near it, minutes later, and the player's marker then hides it.
        Rule("rune", (What.RUNE,), ("[Rune] Target position",), _gone_s("rune") + 5.0, 5.0, while_seen=True),
        Rule("clicker", (What.CLICKER,), ("[Starburst] Lie Detector notice",), 5.0, 5.0),
        Rule(
            "captcha", (What.CAPTCHA,), ("[LieDetector] Captcha detected", "[Starburst] the captcha opened"), 5.0, 5.0
        ),
        Rule("figure", (What.FIGURE,), ("[LieDetector] figure minigame window",), 5.0, 5.0),
        Rule("violetta", (What.VIOLETTA,), ("[LieDetector] violetta minigame window",), 5.0, 5.0),
        Rule("room_of_truth", (What.ROOM_OF_TRUTH,), ("[RoomOfTruth] Jailed",), 10.0, 10.0),
        Rule("death", (What.DEATH,), ("[Revive] Death detected",), 5.0, 5.0),
        # The message flashes with each pick-up, and each side counts three hits of its own.
        Rule("max_meso", (What.MAX_MESO,), ("[MaxMeso] Confirmed message",), 15.0, 15.0),
        # Legacy looks for the client's box once a minute, and for the login screen after a black screen only.
        Rule("client_error", (What.CLIENT_ERROR,), ("[ServerMonitor] Client error dialog",), 75.0, 5.0),
        Rule(
            "lost_connection",
            (What.DISCONNECTED, What.LOGIN_SCREEN),
            ("[Notifier] Login screen detected",),
            before_s=120.0,
            after_s=30.0,
        ),
    )


LIE_DETECTORS = frozenset({"clicker", "captcha", "figure", "violetta"})


def wanted(text: str) -> bool:
    """True for a line of the legacy log that the check has a use for: a sighting, or a minute of capture."""
    return any(text.startswith(rule.lines) for rule in rules()) or CAPTURE_LINE.search(text) is not None


@dataclass(frozen=True, slots=True)
class Pair:
    """A legacy line and the agent's sighting of the same thing."""

    legacy: LegacyLine
    agent: AgentSighting


@dataclass(frozen=True, slots=True)
class Comparison:
    """One kind, compared."""

    rule: Rule
    matched: tuple[Pair, ...]
    only_legacy: tuple[LegacyLine, ...]
    only_agent: tuple[AgentSighting, ...]

    @property
    def kind(self) -> str:
        """Its name in the summary."""
        return self.rule.kind

    @property
    def legacy_count(self) -> int:
        """How often legacy logged it."""
        return len(self.matched) + len(self.only_legacy)

    @property
    def agent_count(self) -> int:
        """How often the agent saw it. One that answers several lines is one."""
        return len({id(pair.agent) for pair in self.matched}) + len(self.only_agent)

    def as_json(self) -> dict[str, object]:
        """The kind's part of the summary."""
        return {
            "legacy": self.legacy_count,
            "agent": self.agent_count,
            "matched": len(self.matched),
            "pairs": [
                {
                    "legacy_at": time_text(pair.legacy.at),
                    "agent_first_s": round((pair.legacy.at - pair.agent.at).total_seconds(), 2),
                    **_sighting_json(pair.agent),
                }
                for pair in self.matched
            ],
            "only_legacy": [{"at": time_text(line.at), "line": self._shown(line)} for line in self.only_legacy],
            "only_agent": [_sighting_json(sighting) for sighting in self.only_agent],
        }

    def _shown(self, line: LegacyLine) -> str:
        begins = next(start for start in self.rule.lines if line.text.startswith(start))
        return clean_line(line.text[:SHOWN_TEXT], begins)


def time_text(at: datetime) -> str:
    """A time as every part of the summary writes it: the machine's local time with its offset."""
    return at.astimezone().isoformat(timespec="milliseconds")


def compare(lines: Iterable[LegacyLine], sightings: Sequence[AgentSighting]) -> tuple[Comparison, ...]:
    """Every kind. ``lines`` are those of the time in which the agent watched; ``sightings`` may begin earlier."""
    kept = list(lines)
    return tuple(_compare_kind(rule, kept, sightings) for rule in rules())


def _compare_kind(rule: Rule, lines: Sequence[LegacyLine], sightings: Sequence[AgentSighting]) -> Comparison:
    names = {what.value for what in rule.whats}
    seen = sorted((one for one in sightings if one.what in names), key=lambda one: one.at)
    logged = sorted((line for line in lines if line.text.startswith(rule.lines)), key=lambda line: line.at)
    found = _by_life(rule, logged, seen) if rule.while_seen else _by_distance(rule, logged, seen)
    used = set(found.values())
    return Comparison(
        rule,
        tuple(Pair(line, seen[found[number]]) for number, line in enumerate(logged) if number in found),
        tuple(line for number, line in enumerate(logged) if number not in found),
        tuple(sighting for number, sighting in enumerate(seen) if number not in used),
    )


def _by_life(rule: Rule, logged: Sequence[LegacyLine], seen: Sequence[AgentSighting]) -> dict[int, int]:
    """For each line the newest sighting that was there when it was written."""
    found: dict[int, int] = {}
    for number, line in enumerate(logged):
        for other, sighting in enumerate(seen):
            begins = sighting.at - timedelta(seconds=rule.after_s)
            if begins <= line.at <= sighting.until + timedelta(seconds=rule.before_s):
                found[number] = other
    return found


def _by_distance(rule: Rule, logged: Sequence[LegacyLine], seen: Sequence[AgentSighting]) -> dict[int, int]:
    """One sighting for one line: as many pairs as there can be, and of those the ones least far apart in all.

    Both are in order of time, and the best pairs then never cross, so each cell needs its three neighbours only.
    """
    best: list[list[tuple[int, float]]] = [[(0, 0.0)] * (len(seen) + 1) for _ in range(len(logged) + 1)]
    for i, line in enumerate(logged, start=1):
        for j, sighting in enumerate(seen, start=1):
            best[i][j] = max(best[i - 1][j], best[i][j - 1], _with_pair(rule, line, sighting, best[i - 1][j - 1]))
    found: dict[int, int] = {}
    i, j = len(logged), len(seen)
    while i and j:
        if best[i][j] == best[i - 1][j]:
            i -= 1
        elif best[i][j] == best[i][j - 1]:
            j -= 1
        else:
            i, j = i - 1, j - 1
            found[i] = j
    return found


def _with_pair(rule: Rule, line: LegacyLine, sighting: AgentSighting, so_far: tuple[int, float]) -> tuple[int, float]:
    """Pairs and their closeness with this one more; nothing when the two cannot belong together."""
    ahead_s = (line.at - sighting.at).total_seconds()
    if not -rule.after_s <= ahead_s <= rule.before_s:
        return -1, 0.0
    return so_far[0] + 1, so_far[1] - abs(ahead_s)


def _sighting_json(sighting: AgentSighting) -> dict[str, object]:
    return {
        "what": plain_word(sighting.what),
        "agent_at": time_text(sighting.at),
        "seen_for_s": round((sighting.until - sighting.at).total_seconds(), 1),
        "frame_seq": sighting.frame_seq,
        "score": sighting.score,
        "in_events": sighting.in_events,
        "in_log": sighting.in_log,
    }
