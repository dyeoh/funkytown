"""The time in which both run: a look every few seconds, and the guard's word after each."""

from __future__ import annotations

from collections.abc import Callable

from maple_contracts.api.v1 import StatusResponse
from maple_core.timing import Clock, Deadline, sleep

from .agent_page import AgentPage, EventReader
from .child import BELOW_NORMAL, PRIORITIES, Child
from .errors import CheckAbortedError
from .guard import Guard
from .http_page import PageError
from .legacy import LegacyPage, LegacyStatus, LogReader
from .options import Options, Surroundings
from .start import IMAGE_THREADS
from .story import Story
from .summary import Findings

METRICS_EVERY_S = 10.0  # the agent's own window
LOGS_EVERY_S = 600.0  # the bot reads its whole log for each answer, and gives 20 minutes and more
INTERIM_EVERY_S = 60.0
SECONDS_PER_MINUTE = 60.0
SOON_S = 1.0  # between two looks while the agent starts
PROGRAMS = 8


class Due:
    """Says when a thing that is done every ``every_s`` is due. The first time after one such span."""

    def __init__(self, every_s: float, clock: Clock) -> None:
        self._every_s = every_s
        self._clock = clock
        self._next = clock.now() + every_s

    def now(self) -> bool:
        """True when it is due, once."""
        if self._clock.now() < self._next:
            return False
        self._next = self._clock.now() + self._every_s
        return True


class LegacySide:
    """The legacy bot as the check asks it: a silence is noted and counted, and never an error."""

    def __init__(self, page: LegacyPage, logs: LogReader, story: Story, found: Findings) -> None:
        self.logs = logs
        self._page = page
        self._story = story
        self._found = found

    def status(self) -> LegacyStatus | None:
        """The bot now; None when it does not answer."""
        try:
            return self._page.status()
        except PageError as exc:
            self._found.record.unanswered["legacy"] += 1
            self._story.note(str(exc))
            return None


class Watch:
    """Looks at both, the legacy bot first, and raises ``CheckAbortedError`` as soon as the guard says so."""

    def __init__(
        self, options: Options, around: Surroundings, found: Findings, story: Story, legacy: LegacySide
    ) -> None:
        self._options = options
        self._around = around
        self._clock = around.clock
        self._found = found
        self._record = found.record
        self._story = story
        self._legacy = legacy
        self._guard = Guard(found.baseline, self._clock, options.floors)

    def until_it_watches(self, child: Child, page: AgentPage, reader: EventReader) -> None:
        """Wait for the agent, and go on only when it is this bundle's, cannot send input and is heard."""
        self._record.priority = child.priority
        if child.priority != PRIORITIES[BELOW_NORMAL]:
            raise CheckAbortedError("the agent does not run below normal priority")
        deadline = Deadline.after(self._options.patience.agent_s, self._clock)
        status = self._first_status(child, page, deadline)
        if status.version.build is None or status.version.build != self._found.stamp:
            raise CheckAbortedError("the agent that answers is not the one of this bundle")
        self._found.agent_commit = status.version.build.commit
        self._read_metrics(page)
        if self._record.image_threads != IMAGE_THREADS:
            raise CheckAbortedError(f"the agent does not keep to {IMAGE_THREADS} thread for its pictures")
        reader.start()
        while not reader.connected:  # what is seen from here on is in the events as well as in the log
            self._wait_for_agent(child, deadline, "the agent's events could not be listened to")

    def _first_status(self, child: Child, page: AgentPage, deadline: Deadline) -> StatusResponse:
        while (status := self._ask_agent(page)) is None:
            self._wait_for_agent(child, deadline, "the agent's API did not answer after its start")
        return status

    def _wait_for_agent(self, child: Child, deadline: Deadline, otherwise: str) -> None:
        self._protect_legacy(child)
        if deadline.expired:
            raise CheckAbortedError(otherwise)
        sleep(min(SOON_S, self._options.patience.look_s), clock=self._clock)

    def for_the_length(
        self, child: Child, page: AgentPage, reader: EventReader, serve_interim: Callable[[], None]
    ) -> None:
        """Look until the time is over."""
        end = Deadline.after(self._options.minutes * SECONDS_PER_MINUTE, self._clock)
        metrics, logs, interim = (
            Due(every_s, self._clock) for every_s in (METRICS_EVERY_S, LOGS_EVERY_S, INTERIM_EVERY_S)
        )
        while not end.expired:
            legacy = self._protect_legacy(child)
            agent = self._ask_agent(page)
            self._stop_if(self._guard.agent(None if agent is None else agent.watchers_off))
            self._record.add_positions(legacy, agent)
            if metrics.now():
                self._read_metrics(page)
            if logs.now():
                self._legacy.logs.begin()
            self._legacy.logs.take()
            if interim.now():
                self._found.sightings = reader.sightings
                serve_interim()
            sleep(min(self._options.patience.look_s, end.remaining()), clock=self._clock)
        self._read_metrics(page)

    def _protect_legacy(self, child: Child) -> LegacyStatus | None:
        """The legacy bot and the machine come first, before the agent is asked anything."""
        legacy = self._legacy.status()
        reason = self._guard.legacy(legacy)
        self._record.legacy_status_rates = list(self._guard.rates)
        self._stop_if(reason)
        if legacy is not None:
            self._record.add_legacy(legacy)
        reading = self._around.memory.read(PROGRAMS)
        self._record.add_machine(reading)
        self._stop_if(self._guard.machine(None if reading.memory is None else reading.memory.free_mb))
        code = child.exit_code
        if code is not None:
            raise CheckAbortedError(f"the agent ended by itself (exit code {code})")
        return legacy

    def _ask_agent(self, page: AgentPage) -> StatusResponse | None:
        try:
            status = page.status()
        except PageError as exc:
            self._record.unanswered["agent"] += 1
            self._story.note(str(exc))
            return None
        self._record.add_agent(status, self._around.now())
        if not self._record.sent_nothing:
            raise CheckAbortedError("the agent is not watch-only: it names an input backend that can send")
        return status

    def _read_metrics(self, page: AgentPage) -> None:
        try:
            self._record.add_metrics(page.metrics())
        except PageError as exc:
            self._record.unanswered["agent_metrics"] += 1
            self._story.note(str(exc))

    @staticmethod
    def _stop_if(reason: str) -> None:
        if reason:
            raise CheckAbortedError(reason)
