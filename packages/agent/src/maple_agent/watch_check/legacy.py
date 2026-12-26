"""The legacy bot as its read-only status page shows it: its state, its capture rate and its log.

Only GET requests. The page's ``/logs`` reads the whole session log each time, some 20 MB after a
day, inside the bot's own process: it is asked for rarely, and on a thread of its own.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict, ValidationError

from .http_page import Address, PageError, Request, fetch

FARMING = "Enabled"
STATUS_TIMEOUT_S = 10.0
LOGS_TIMEOUT_S = 40.0
LOG_LINES = 5000  # the page's own limit: 20 minutes and more of a farming bot
LATER_THAN_NOW = timedelta(minutes=5)  # module-state: immutable; a line may be so far past the reading, or is older
LINE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})\.(\d{3})\] (.*)$")
COLOUR = re.compile(r"\x1b\[[0-9;]*m")
CAPTURE_LINE = re.compile(r"\bcapture\.stats\b.*\bimages_per_s=(\d+(?:\.\d+)?)(?:\s|$)")


class FromPage(BaseModel):
    """A part of an answer. Fields nobody needs here are ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore", allow_inf_nan=False)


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


@dataclass(frozen=True, slots=True)
class LegacyRestart:
    """The log began anew: the bot was started again. What it wrote between the two times nobody has read."""

    read_last_at: datetime
    noticed_at: datetime


def dated(lines: Iterable[str], now: datetime) -> list[LegacyLine]:
    """``lines``, oldest first, with their dates: the newest is from just before ``now``, and time runs back from it.

    A line without a time of its own, or with one that is none, is left out.
    """
    made: list[LegacyLine] = []
    latest = now + LATER_THAN_NOW
    for line in reversed(list(lines)):
        match = LINE.match(COLOUR.sub("", line))
        if match is None:
            continue
        hour, minute, second, ms = (int(part) for part in match.groups()[:4])
        try:
            at = latest.replace(hour=hour, minute=minute, second=second, microsecond=ms * 1000)
        except ValueError:
            continue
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

    def status(self) -> LegacyStatus:
        """The bot now. ``PageError`` when the page gives none."""
        try:
            return LegacyStatus.model_validate_json(self._get("/status", STATUS_TIMEOUT_S))
        except ValidationError:
            raise PageError(f"{self._address}/status is not a legacy bot's") from None

    def logs(self) -> LegacyLogs:
        """The newest lines of its log."""
        try:
            return LegacyLogs.model_validate_json(self._get(f"/logs?lines={LOG_LINES}", LOGS_TIMEOUT_S))
        except ValidationError:
            raise PageError(f"{self._address}/logs is not a legacy bot's") from None

    def _get(self, path: str, timeout_s: float) -> bytes:
        return fetch(self._address, Request(path, timeout_s))


@dataclass
class LogBook:
    """Puts the readings of the log together: each line once, with what was lost and when the bot began anew."""

    wanted: Callable[[str], bool]
    now: Callable[[], datetime]
    lines: list[LegacyLine] = field(default_factory=list[LegacyLine])
    lost: int = 0  # written between two readings, and more than the page gives
    restarts: list[LegacyRestart] = field(default_factory=list[LegacyRestart])

    def __post_init__(self) -> None:
        self._known: set[LegacyLine] = set()
        self._total = 0
        self._newest = ""  # the last line of the last reading, as it was written
        self._read_at: datetime | None = None

    def add(self, page: LegacyLogs) -> None:
        """Take in one reading."""
        now, before, new = self.now(), self._read_at, page.total - self._total
        if before is not None:
            if self._began_anew(page, new):
                self.restarts.append(LegacyRestart(before, now))
                new = page.total
            self.lost += max(0, new - len(page.lines))
        self._total, self._read_at = page.total, now
        self._newest = page.lines[-1] if page.lines else ""
        for line in dated(page.lines, now):  # all of them: which are new is told by the lines, not by a count
            if self.wanted(line.text) and line not in self._known:
                self._known.add(line)
                self.lines.append(line)

    def _began_anew(self, page: LegacyLogs, new: int) -> bool:
        """The log is shorter than it was, or the line that was its last is not where it should be."""
        if new < 0:
            return True
        place = len(page.lines) - new - 1
        return self._total > 0 and 0 <= place < len(page.lines) and page.lines[place] != self._newest


class LogReader:
    """Reads the log on a thread of its own, so that the guard goes on looking meanwhile."""

    def __init__(self, page: LegacyPage, book: LogBook) -> None:
        self.book = book
        self.failed = 0  # readings the page did not answer
        self._page = page
        self._thread: threading.Thread | None = None
        self._answer: LegacyLogs | None = None

    def begin(self) -> None:
        """Ask for the log, unless an answer is still awaited."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._ask, name="check-legacy-log", daemon=True)
            self._thread.start()

    def take(self) -> bool:
        """Put an answer that has come into the book. True when none is awaited any more."""
        if self._thread is None:
            return True
        if self._thread.is_alive():
            return False
        self._thread = None
        if self._answer is None:
            self.failed += 1
        else:
            self.book.add(self._answer)
        self._answer = None
        return True

    def read(self) -> None:
        """Ask, and wait for the answer; first for one that is still awaited. Bounded by the request's own time."""
        self._finish()
        self.begin()
        self._finish()

    def _finish(self) -> None:
        if self._thread is not None:
            self._thread.join(LOGS_TIMEOUT_S + 1.0)
            self.take()

    def _ask(self) -> None:
        try:
            self._answer = self._page.logs()
        except PageError:
            self._answer = None
