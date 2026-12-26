"""The legacy log's sightings beside the agent's, kind by kind.

What belongs together is the table in ``packages/agent/README.md``. The legacy bot looks only while
it farms, so what only the agent has seen is told and is no fault; what only legacy has seen is.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..watch import What
from .legacy import LegacyLine
from .sightings import AgentSighting

SHOWN_TEXT = 200


@dataclass(frozen=True, slots=True)
class Rule:
    """One kind of sighting: what the agent calls it, how the legacy line begins, and how far apart they may be.

    The agent's time may lie ``before_s`` ahead of the legacy line and ``after_s`` behind it. With
    ``shared`` one sighting answers several lines: legacy writes one for each try at the same thing.
    """

    kind: str
    whats: tuple[What, ...]
    lines: tuple[str, ...]
    before_s: float
    after_s: float
    shared: bool = False


RULES = (
    # Legacy logs a rune when it stands near it. It gives up, with a siren, 360 s after it saw it.
    Rule("rune", (What.RUNE,), ("[Rune] Target position",), before_s=420.0, after_s=5.0, shared=True),
    Rule("clicker", (What.CLICKER,), ("[Starburst] Lie Detector notice",), 5.0, 5.0),
    Rule("captcha", (What.CAPTCHA,), ("[LieDetector] Captcha detected", "[Starburst] the captcha opened"), 5.0, 5.0),
    Rule("figure", (What.FIGURE,), ("[LieDetector] figure minigame window",), 5.0, 5.0),
    Rule("violetta", (What.VIOLETTA,), ("[LieDetector] violetta minigame window",), 5.0, 5.0),
    Rule("room_of_truth", (What.ROOM_OF_TRUTH,), ("[RoomOfTruth] Jailed",), 10.0, 10.0),
    Rule("death", (What.DEATH,), ("[Revive] Death detected",), 5.0, 5.0),
    # The message flashes with each pick-up, and each side counts three hits of its own.
    Rule("max_meso", (What.MAX_MESO,), ("[MaxMeso] Confirmed message",), 15.0, 15.0),
    # Legacy looks for the client's box once a minute, and for the login screen after a black screen only.
    Rule("client_error", (What.CLIENT_ERROR,), ("[ServerMonitor] Client error dialog",), 75.0, 5.0),
    Rule("lost_connection", (What.DISCONNECTED, What.LOGIN_SCREEN), ("[Notifier] Login screen detected",), 120.0, 30.0),
)
LIE_DETECTORS = frozenset({"clicker", "captcha", "figure", "violetta"})


@dataclass(frozen=True, slots=True)
class Pair:
    """A legacy line and the agent's sighting of the same thing."""

    legacy: LegacyLine
    agent: AgentSighting


@dataclass(frozen=True, slots=True)
class Comparison:
    """One kind, compared."""

    kind: str
    matched: tuple[Pair, ...]
    only_legacy: tuple[LegacyLine, ...]
    only_agent: tuple[AgentSighting, ...]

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
            "only_legacy": [{"at": time_text(line.at), "line": line.text[:SHOWN_TEXT]} for line in self.only_legacy],
            "only_agent": [_sighting_json(sighting) for sighting in self.only_agent],
        }


def time_text(at: datetime) -> str:
    """A time as every part of the summary writes it: the machine's local time with its offset."""
    return at.astimezone().isoformat(timespec="milliseconds")


def compare(lines: Iterable[LegacyLine], sightings: Sequence[AgentSighting]) -> tuple[Comparison, ...]:
    """Every kind. ``lines`` are those of the time in which the agent watched; ``sightings`` may begin earlier."""
    kept = [line for line in lines if line.text.startswith("[")]
    return tuple(_compare_kind(rule, kept, sightings) for rule in RULES)


def _compare_kind(rule: Rule, lines: Sequence[LegacyLine], sightings: Sequence[AgentSighting]) -> Comparison:
    wanted = {what.value for what in rule.whats}
    seen = sorted((sighting for sighting in sightings if sighting.what in wanted), key=lambda sighting: sighting.at)
    matched: list[Pair] = []
    missed: list[LegacyLine] = []
    used: set[int] = set()
    for line in sorted((line for line in lines if line.text.startswith(rule.lines)), key=lambda line: line.at):
        near = [number for number, sighting in enumerate(seen) if _belongs(rule, line, sighting)]
        if not rule.shared:
            near = [number for number in near if number not in used][:1]  # the oldest: leaves the most for later lines
        if not near:
            missed.append(line)
            continue
        used.add(near[-1])
        matched.append(Pair(line, seen[near[-1]]))
    alone = tuple(sighting for number, sighting in enumerate(seen) if number not in used)
    return Comparison(rule.kind, tuple(matched), tuple(missed), alone)


def _belongs(rule: Rule, line: LegacyLine, sighting: AgentSighting) -> bool:
    earliest, latest = line.at - timedelta(seconds=rule.before_s), line.at + timedelta(seconds=rule.after_s)
    return earliest <= sighting.at <= latest


def _sighting_json(sighting: AgentSighting) -> dict[str, object]:
    return {
        "what": sighting.what,
        "agent_at": time_text(sighting.at),
        "frame_seq": sighting.frame_seq,
        "score": sighting.score,
        "in_events": sighting.in_events,
    }
