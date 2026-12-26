"""The legacy bot as its read-only status page shows it: its state, its capture rate and its log.

Only GET requests. The page's ``/logs`` reads the whole session log each time, some 20 MB after a
day, inside the bot's own process: it is asked for rarely.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict, ValidationError

from .http_page import Address, PageError, Request, fetch

FARMING = "Enabled"
STATUS_TIMEOUT_S = 10.0
LOGS_TIMEOUT_S = 40.0
LOG_LINES = 5000  # the page's own limit: 20 minutes and more of a farming bot
LATER_THAN_NOW = timedelta(
    minutes=5
)  # module-state: immutable; a line's time may be so far past the reading, or else is yesterday's
LINE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})\.(\d{3})\] (.*)$")
COLOUR = re.compile(r"\x1b\[[0-9;]*m")
CAPTURE_LINE = re.compile(r"\bcapture\.stats\b.*\bimages_per_s=([0-9.]+)")


class FromPage(BaseModel):
    """A part of an answer. Fields nobody needs here are ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore")


class LegacyCapture(FromPage):
    """The bot's last finished minute of capture. Empty before the first."""

    window_s: float | None = None
    images_per_s: float | None = None
    samples_per_s: float | None = None
    age_ms_p50: float | None = None
    age_ms_p95: float | None = None


class LegacyStatus(FromPage):
    """``/status``."""

    state: str
    capture: LegacyCapture = LegacyCapture()
    player_pos: tuple[float, float] | None = None
    watchers_idle_s: float | None = None

    @property
    def farming(self) -> bool:
        """True while the bot farms."""
        return self.state == FARMING


class LegacyLogs(FromPage):
    """``/logs``: the newest lines, and how many the log has."""

    lines: tuple[str, ...]
    total: int


@dataclass(frozen=True, slots=True)
class LegacyLine:
    """One line of the legacy log with its time, which the log gives without a date."""

    at: datetime
    text: str


def dated(lines: Iterable[str], now: datetime) -> list[LegacyLine]:
    """``lines``, oldest first, with their dates: the newest is from just before ``now``, and time runs back from it.

    A line without a time of its own is left out.
    """
    made: list[LegacyLine] = []
    latest = now + LATER_THAN_NOW
    for line in reversed(list(lines)):
        match = LINE.match(COLOUR.sub("", line))
        if match is None:
            continue
        hour, minute, second, ms = (int(part) for part in match.groups()[:4])
        at = latest.replace(hour=hour, minute=minute, second=second, microsecond=ms * 1000)
        if at > latest:
            at -= timedelta(days=1)
        made.append(LegacyLine(at, match.group(5)))
        latest = at + LATER_THAN_NOW  # threads write their lines a moment out of order
    made.reverse()
    return made


def capture_rates(lines: Iterable[LegacyLine]) -> list[tuple[datetime, float]]:
    """The images a second of each minute the log has a line about, with the time it ended."""
    found = ((line.at, CAPTURE_LINE.search(line.text)) for line in lines)
    return [(at, float(match.group(1))) for at, match in found if match is not None]


class LegacyPage:
    """The status page. ``now`` gives the machine's local time, which the bot's log is written in."""

    def __init__(self, address: Address, now: Callable[[], datetime]) -> None:
        self._address = address
        self._now = now
        self._total = 0  # lines the log had when it was read last
        self.lost_lines = 0  # written between two readings and more than the page gives
        self.restarts = 0  # the log began anew

    def status(self) -> LegacyStatus:
        """The bot now. ``PageError`` when the page gives none."""
        try:
            return LegacyStatus.model_validate_json(self._get("/status", STATUS_TIMEOUT_S))
        except ValidationError:
            raise PageError(f"{self._address}/status is not a legacy bot's") from None

    def new_lines(self) -> list[LegacyLine]:
        """The log's lines since the last call; at the first the newest 5000."""
        try:
            page = LegacyLogs.model_validate_json(self._get(f"/logs?lines={LOG_LINES}", LOGS_TIMEOUT_S))
        except ValidationError:
            raise PageError(f"{self._address}/logs is not a legacy bot's") from None
        if page.total < self._total:
            self.restarts += 1
            self._total = 0
        first, new = self._total == 0, page.total - self._total
        if not first:
            self.lost_lines += max(0, new - len(page.lines))
        self._total = page.total
        return dated(page.lines[-new:] if new else (), self._now())

    def _get(self, path: str, timeout_s: float) -> bytes:
        return fetch(self._address, Request(path, timeout_s))
