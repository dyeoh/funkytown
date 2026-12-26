"""The check from beginning to end. Every wait in it is bounded."""

from __future__ import annotations

import json
import sys
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from ipaddress import IPv4Address
from pathlib import Path

from maple_contracts.api.v1 import StatusResponse
from maple_contracts.common import BuildStamp
from maple_core.errors import MapleError
from maple_core.secrets import default_resolver
from maple_core.settings import child_environment
from maple_core.timing import SYSTEM_CLOCK, Clock, Deadline, sleep

from ..api import MemoryReader
from ..api.settings import DEFAULT_PORT, LOOPBACK
from ..bundle import BundleError, needed_assets, problems
from ..bundle.manifest import read_sealed
from ..control.surface import utc_now
from ..folders import ASSETS, DataFolder, data_folder, installation
from ..settings import ENV_PREFIX, AgentSettings, load_agent_settings
from .agent_page import AgentPage, EventReader
from .child import Child, step_back
from .guard import Floors, Guard
from .http_page import Address, PageError
from .legacy import LegacyPage, LegacyStatus, capture_rates
from .ports import free_port, somebody_listens
from .quiet import QuietMinute
from .sightings import AgentSighting, log_records, seen_in_log, servable_log, together
from .story import AGENT_LOG, SUMMARY, Story
from .summary import ABORTED, COMPLETE, RUNNING, Findings, summarize

LEGACY_ADDRESS = Address(
    LOOPBACK, 8377
)  # module-state: frozen; by number: Windows would first try IPv6 for "localhost"
OUT = Path(r"C:\funkytown\logs\debug\agent")
MAX_MINUTES = 240.0
LOOK_S = 5.0
METRICS_EVERY_S = 10.0  # the agent's own window
LOGS_EVERY_S = 600.0  # the bot reads its whole log for each answer, and gives 20 minutes and more
INTERIM_EVERY_S = 60.0
SECONDS_PER_MINUTE = 60.0
BEFORE = timedelta(minutes=15)  # module-state: immutable; of the legacy log, for its usual capture rate

STOPS_WITHIN_S = 20.0  # the agent takes 15 s at most, and under one as a rule
GONE_WITHIN_S = 5.0  # when the legacy bot suffers meanwhile
STREAM_ENDS_WITHIN_S = 5.0
CONSOLE_LINES = 20
THREADS = "1"  # one look runs at a time: more threads would only take cores from the game and the legacy bot
THREAD_VARIABLES = (f"{ENV_PREFIX}IMAGE_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


class CheckAbortedError(MapleError):
    """The check cannot begin, or must end now. The text says why."""


@dataclass(frozen=True, slots=True)
class Patience:
    """How long each wait may last."""

    legacy_s: float = 120.0  # for the legacy bot's page to answer at all
    farming_s: float = 900.0  # for a whole quiet minute of farming
    agent_s: float = 90.0  # for the agent's API, on a slow machine
    look_s: float = LOOK_S


@dataclass(frozen=True, slots=True)
class Options:
    """What the check is run with. The defaults are a game machine's."""

    minutes: float = 60.0
    legacy: Address = LEGACY_ADDRESS
    agent_port: int = DEFAULT_PORT  # 0: one the system chooses
    data_dir: Path | None = None
    out: Path = OUT
    replay: Path | None = None  # a recording in place of the game, for a trial
    floors: Floors = field(default_factory=Floors)
    patience: Patience = field(default_factory=Patience)


@dataclass(frozen=True, slots=True)
class ChildPlan:
    """How the agent is started."""

    command: Sequence[str]
    environment: dict[str, str]
    folder: DataFolder
    settings: AgentSettings
    address: Address


@dataclass(frozen=True, slots=True)
class Surroundings:
    """What tests put their own of in the place of."""

    clock: Clock = SYSTEM_CLOCK
    now: Callable[[], datetime] = lambda: utc_now().astimezone()
    bundle: Callable[[], Path] = installation
    memory: MemoryReader = field(default_factory=MemoryReader)
    step_back: Callable[[], None] = step_back
    start: Callable[[ChildPlan, Path], Child] = lambda plan, output: Child(plan.command, plan.environment, output)


class WatchCheck:
    """One run of the check. ``run`` once."""

    def __init__(self, options: Options, around: Surroundings | None = None) -> None:
        self._options = options
        self._around = around or Surroundings()
        self._clock = self._around.clock
        self.story = Story(options.out, self._around.now, self._clock)
        self._legacy = LegacyPage(options.legacy, self._around.now)
        self.found = Findings(started_at=self._around.now(), minutes_asked=options.minutes, replay=options.replay)

    def run(self) -> int:
        """Everything, in order. 0 when the check ran to its end, whatever it found."""
        found, say = self.found, self.story.say
        self._serve_summary(RUNNING, "it has begun")
        try:
            self._prepare()
            self._watch_with_the_agent()
            outcome, reason = COMPLETE, ""
        except CheckAbortedError as exc:
            outcome, reason = ABORTED, str(exc)
        except KeyboardInterrupt:
            outcome, reason = ABORTED, "it was ended by hand (Ctrl+C)"
        except Exception as exc:  # noqa: BLE001 (whatever it is, the result is written, with the traceback beside it)
            outcome, reason = ABORTED, f"the check itself failed: {type(exc).__name__}: {exc}"
            self.story.note(traceback.format_exc())
        self._serve_summary(outcome, reason)
        say(f"{outcome}{': ' if reason else ''}{reason}")
        for line in found.in_words():
            say(line)
        say(f"The result is in {self.story.folder / SUMMARY}")
        if found.agent_gone is False:
            say("THE AGENT MAY STILL RUN: closing this window ends it.")
        else:
            say("No agent runs any more. This window may be closed.")
        return 0 if outcome == COMPLETE else 1

    # --- before the agent -------------------------------------------------------------------

    def _prepare(self) -> None:
        found, story = self.found, self.story
        self._around.step_back()
        story.say("checking the bundle...")
        root = self._around.bundle()
        found.stamp = checked_bundle(root)
        story.say(f"the bundle is whole: {found.stamp.version} @ {found.stamp.commit}")
        story.note(f"interpreter {sys.executable}, path {sys.path}")
        found.baseline = self._quiet_minute()
        lines = self._legacy.new_lines()
        since = self._around.now() - BEFORE
        found.legacy_before = [rate for at, rate in capture_rates(lines) if at >= since] or [found.baseline]
        found.lines.extend(lines)
        memory = self._around.memory.read(8)
        found.programs_before = [program.model_dump() for program in memory.processes]
        if memory.memory is not None:
            found.free_mb_before = free = memory.memory.free_mb
            if free < self._options.floors.free_mb_to_start:
                raise CheckAbortedError(
                    f"only {free} MB of memory is free, {self._options.floors.free_mb_to_start} wanted"
                )

    def _quiet_minute(self) -> float:
        """The legacy bot's capture rate over one whole minute of farming that this check has seen begin and end."""
        self._first_answer()
        self.story.say("waiting for a whole minute of farming with a healthy capture rate...")
        deadline = Deadline.after(self._options.patience.farming_s, self._clock)
        floor = self._options.floors.healthy_rate
        quiet = QuietMinute(floor, self._clock, self.story.say)
        while not deadline.expired:
            rate = quiet.look(self._ask_legacy())
            if rate is not None:
                return rate
            sleep(self._options.patience.look_s, clock=self._clock)
        raise CheckAbortedError(
            f"the legacy bot did not farm for a whole minute with {floor:.0f} images a second or more"
            f" within {self._options.patience.farming_s / SECONDS_PER_MINUTE:.0f} minutes"
        )

    def _first_answer(self) -> None:
        deadline = Deadline.after(self._options.patience.legacy_s, self._clock)
        while self._ask_legacy() is None:
            if deadline.expired:
                raise CheckAbortedError(f"the legacy bot's status page at {self._options.legacy} does not answer")
            sleep(self._options.patience.look_s, clock=self._clock)

    def _ask_legacy(self) -> LegacyStatus | None:
        try:
            return self._legacy.status()
        except PageError as exc:
            self.found.record.unanswered["legacy"] += 1
            self.story.note(str(exc))
            return None

    # --- with the agent ---------------------------------------------------------------------

    def _watch_with_the_agent(self) -> None:
        plan = plan_child(self._options)
        self.story.say(f"starting the agent, watch-only, on {plan.address}...")
        guard = Guard(self.found.baseline, self._clock, self._options.floors)
        page = AgentPage(plan.address, default_resolver(plan.folder.root), plan.settings.api.token)
        reader = EventReader(page)
        self.found.agent_started_at = self._around.now()
        began = self._clock.now()
        plan.folder.make()
        console = plan.folder.log_file.with_name("console.log")
        with self._around.start(plan, console) as child:
            watch, within_s = Watch(self, guard, page, child, reader), STOPS_WITHIN_S
            try:
                watch.until_it_answers()
                reader.start()
                self.found.watching_from = self._around.now()
                self.story.say(f"the agent watches and cannot send input; {self._options.minutes:g} minutes to go")
                watch.for_the_length()
            except CheckAbortedError:
                within_s = GONE_WITHIN_S
                raise
            finally:
                self.found.watched_until = self._around.now()
                watch.note_use(self._clock.now() - began)
                self._end(child, page, within_s)
                reader.stop(STREAM_ENDS_WITHIN_S)
                self._collect(plan.folder, console, reader)

    def _end(self, child: Child, page: AgentPage, within_s: float) -> None:
        """The agent's end: asked for, waited for, and forced when it does not come."""
        if child.exit_code is None:
            try:
                page.stop()
            except (PageError, ValueError) as exc:
                self.story.note(f"the agent could not be asked to stop: {exc}")
            else:
                child.wait(within_s)
        self.found.agent_exit_code = child.exit_code
        if child.exit_code is None:
            self.story.say("the agent did not end by itself: it is ended")
        self.found.agent_gone = child.end()
        self.story.say(f"the agent has ended (exit code {self.found.agent_exit_code})")

    def _collect(self, folder: DataFolder, console: Path, reader: EventReader) -> None:
        """What the two have written meanwhile. Nothing here may hide why the check ended."""
        found = self.found
        found.lost_events, found.event_connections = reader.lost_events, reader.connections
        self.read_legacy_log()
        try:
            records = list(log_records(folder.log_file, found.agent_started_at or found.started_at))
            found.sightings = together(reader.sightings, seen_in_log(records))
            self.story.serve(AGENT_LOG, servable_log(records))
            if not records:
                said = console.read_text(encoding="utf-8", errors="replace").splitlines()[-CONSOLE_LINES:]
                self.story.note("\n".join(["the agent has no log; it said:", *(x for x in said if "token" not in x)]))
        except OSError as exc:
            self.story.note(f"the agent's log could not be read: {type(exc).__name__}")

    def read_legacy_log(self) -> None:
        """Take in what is new in the legacy log."""
        found = self.found
        try:
            found.lines.extend(self._legacy.new_lines())
        except PageError as exc:
            found.record.unanswered["legacy_logs"] += 1
            self.story.note(str(exc))
        found.lost_lines, found.legacy_restarts = self._legacy.lost_lines, self._legacy.restarts

    # --- what is written --------------------------------------------------------------------

    def _serve_summary(self, outcome: str, reason: str) -> None:
        found = self.found
        found.written_at, found.outcome, found.reason = self._around.now(), outcome, reason
        self.story.serve(SUMMARY, json.dumps(summarize(found), indent=1))

    def serve_interim(self, sightings: list[AgentSighting], looks: int) -> None:
        """The summary so far, in case the window is closed: then it stays RUNNING and grows old."""
        self.found.sightings = sightings
        self._serve_summary(RUNNING, f"{looks} looks so far")

    @property
    def options(self) -> Options:
        """What it was started with."""
        return self._options

    @property
    def around(self) -> Surroundings:
        """The clock, the time and the machine."""
        return self._around

    def ask_legacy(self) -> LegacyStatus | None:
        """The legacy bot now; None, and a note, when it does not answer."""
        return self._ask_legacy()


class Watch:
    """The time in which both run: a look every few seconds, and the guard's word after each."""

    def __init__(self, check: WatchCheck, guard: Guard, page: AgentPage, child: Child, reader: EventReader) -> None:
        self._check = check
        self._guard = guard
        self._page = page
        self._child = child
        self._reader = reader
        self._record = check.found.record
        self._clock = check.around.clock
        self._looks = 0

    def until_it_answers(self) -> None:
        """Wait for the agent's first status, and go on only when it says that it cannot send input."""
        deadline = Deadline.after(self._check.options.patience.agent_s, self._clock)
        while True:
            self._protect_legacy()
            status = self._ask_agent()
            if status is not None:
                break
            if deadline.expired:
                raise CheckAbortedError("the agent's API did not answer after its start: see watch_agent.log")
            sleep(1.0, clock=self._clock)
        build = status.version.build
        if build is None or build != self._check.found.stamp:
            raise CheckAbortedError("the agent that answers is not the one of this bundle")
        self._check.found.agent_version = status.version

    def for_the_length(self) -> None:
        """Look until the time is over. ``CheckAbortedError`` when the guard says so."""
        end = Deadline.after(self._check.options.minutes * SECONDS_PER_MINUTE, self._clock)
        self._read_metrics()  # at once: a check that is soon cut short has them too
        metrics, logs, interim = (
            Due(every_s, self._clock) for every_s in (METRICS_EVERY_S, LOGS_EVERY_S, INTERIM_EVERY_S)
        )
        while not end.expired:
            legacy = self._protect_legacy()
            agent = self._ask_agent()
            self._stop_if(self._guard.agent(None if agent is None else agent.watchers_off))
            self._record.add_positions(legacy, agent)
            if metrics.now():
                self._read_metrics()
            if logs.now():
                self._check.read_legacy_log()
            if interim.now():
                self._check.serve_interim(self._reader.sightings, self._looks)
            self._looks += 1
            sleep(min(self._check.options.patience.look_s, end.remaining()), clock=self._clock)
        self._read_metrics()

    def note_use(self, lasted_s: float) -> None:
        """What the agent has taken in all, read while it is still there."""
        self._record.use = self._child.use() or self._record.use
        if self._record.use is not None and lasted_s > 0:
            self._check.found.processor_share = round(self._record.use.processor_s / lasted_s, 3)

    def _protect_legacy(self) -> LegacyStatus | None:
        """The legacy bot and the machine come first, before the agent is asked anything."""
        legacy = self._check.ask_legacy()
        self._stop_if(self._guard.legacy(legacy))
        self._record.legacy_status_rates = self._guard.rates
        if legacy is not None:
            self._record.add_legacy(legacy)
        reading = self._check.around.memory.read(8)
        self._record.add_machine(reading)
        self._stop_if(self._guard.machine(None if reading.memory is None else reading.memory.free_mb))
        if self._child.exit_code is not None:
            raise CheckAbortedError(f"the agent ended by itself (exit code {self._child.exit_code})")
        return legacy

    def _ask_agent(self) -> StatusResponse | None:
        try:
            status = self._page.status()
        except PageError as exc:
            self._record.unanswered["agent"] += 1
            self._check.story.note(str(exc))
            return None
        self._record.add_agent(status, self._check.around.now())
        if not self._record.sent_nothing:
            raise CheckAbortedError(f"the agent is not watch-only: its input backend is {status.input.backend.value}")
        return status

    def _read_metrics(self) -> None:
        try:
            self._record.add_metrics(self._page.metrics())
        except PageError as exc:
            self._record.unanswered["agent_metrics"] += 1
            self._check.story.note(str(exc))

    @staticmethod
    def _stop_if(reason: str) -> None:
        if reason:
            raise CheckAbortedError(reason)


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


def checked_bundle(root: Path) -> BuildStamp:
    """The stamp of the bundle in ``root``, when every file of it is as it was built."""
    wrong = problems(root)
    if wrong:
        raise CheckAbortedError("the bundle is not whole: " + "; ".join(wrong))
    try:
        needed_assets(root / ASSETS)
        return read_sealed(root)[0]
    except BundleError as exc:
        raise CheckAbortedError(str(exc)) from None


def plan_child(options: Options) -> ChildPlan:
    """The agent's command and environment. The variables win over its settings file, whatever that says."""
    port = options.agent_port or free_port()
    if somebody_listens(Address(LOOPBACK, port)):
        raise CheckAbortedError(f"something listens on port {port} already: an agent that was left behind?")
    environment = child_environment(
        {
            f"{ENV_PREFIX}WATCH_ONLY": "true",
            f"{ENV_PREFIX}API__BIND_HOST": LOOPBACK,
            f"{ENV_PREFIX}API__PORT": str(port),
            **dict.fromkeys(THREAD_VARIABLES, THREADS),
        }
    )
    folder = data_folder(options.data_dir)
    settings = load_agent_settings(folder.settings_file, environment)
    if not settings.watch_only or settings.api.bind_host != IPv4Address(LOOPBACK) or settings.api.port != port:
        raise CheckAbortedError("the agent's settings do not come out as watch-only on this machine alone")
    command = [sys.executable, "-B", "-m", "maple_agent", "--data-dir", str(folder.root)]
    if options.replay is not None:
        command += ["--replay", str(options.replay)]
    return ChildPlan(command, environment, folder, settings, Address(LOOPBACK, port))
