"""The check from beginning to end. Every wait in it is bounded, and every way out of it ends the agent."""

from __future__ import annotations

import json
import sys
import traceback
from dataclasses import dataclass
from datetime import timedelta

from maple_contracts.common import BuildStamp
from maple_core.errors import MapleError
from maple_core.secrets import default_resolver
from maple_core.timing import Deadline, sleep

from ..bundle import BundleError
from ..folders import DataFolder, data_folder
from .agent_page import AgentPage, EventReader
from .child import Child, ChildError
from .compare import wanted
from .criteria import Result
from .errors import CheckAbortedError
from .interrupts import Interrupts
from .legacy import LegacyPage, LogBook, LogReader, capture_rates
from .options import Options, Surroundings
from .quiet import QuietMinutes
from .served import served_log
from .sightings import AgentLog, together
from .start import check_again, checked_bundle, plan_child
from .story import AGENT_LOG, SUMMARY, Story
from .summary import ABORTED, COMPLETE, RUNNING, Findings, summarize
from .watch import PROGRAMS, SECONDS_PER_MINUTE, LegacySide, Watch

BEFORE = timedelta(minutes=15)  # module-state: immutable; of the legacy log, for its usual capture rate
STOPS_WITHIN_S = 20.0  # the agent takes 15 s at most, and under one as a rule
GONE_WITHIN_S = 5.0  # after anything but a check that ran to its end
STREAM_ENDS_WITHIN_S = 5.0
WENT_WELL, CUT_SHORT, FAILED = 0, 1, 3  # 2 is argparse's
FULL_LOGS_ARE = (
    r"the logs folder of the agent's data folder on that machine (as a rule %LOCALAPPDATA%\maple-agent\logs)"
)


@dataclass(frozen=True, slots=True)
class Ending:
    """How the check came out."""

    outcome: str
    reason: str = ""


class WatchCheck:
    """One run of the check. ``run`` once.

    Raises ``OSError`` when its folders cannot be written, and ``SettingsError`` when there is no data folder.
    """

    def __init__(self, options: Options, around: Surroundings | None = None) -> None:
        self._options = options
        self._around = around or Surroundings()
        self._clock = self._around.clock
        self._folder = data_folder(options.data_dir)
        self.story = Story(options.out, self._folder.log_file.parent, self._around.now, self._clock)
        self.found = Findings(
            started_at=self._around.now(), minutes_asked=options.minutes, replayed=options.replay is not None
        )
        page = LegacyPage(options.legacy, self._around.now)
        self._legacy = LegacySide(page, LogReader(page, LogBook(wanted, self._around.now)), self.story, self.found)
        self._interrupts = Interrupts()

    def run(self) -> int:
        """Everything, in order. 0: to its end and nothing failed; 3: to its end and something did; 1: cut short."""
        with self._interrupts:
            ending = self._judged_run()
            self._interrupts.ignore()
            return self._tell(ending)

    def _judged_run(self) -> Ending:
        try:
            self._serve_summary(Ending(RUNNING, "it has begun"))
            self._watch_with_the_agent(self._prepare())
        except CheckAbortedError as exc:
            self.story.note(exc.details)
            return Ending(ABORTED, str(exc))
        except ChildError as exc:
            return Ending(ABORTED, str(exc))
        except KeyboardInterrupt:
            return Ending(ABORTED, "it was ended by hand (Ctrl+C)")
        except Exception as exc:  # noqa: BLE001 (whatever it is, the result is written, and the full log has it all)
            self.story.note(traceback.format_exc())
            return Ending(ABORTED, f"the check itself failed ({type(exc).__name__}): the full log says where")
        return Ending(COMPLETE)

    def _tell(self, ending: Ending) -> int:
        found, story = self.found, self.story
        self._serve_summary(ending)
        story.say(f"{ending.outcome}{': ' if ending.reason else ''}{ending.reason}")
        for line in found.in_words():
            story.say(line)
        story.show(f"The result is in {story.folder / SUMMARY}")
        if found.agent_gone is False:
            story.say("THE AGENT MAY STILL RUN: it ends when this window is closed.")
        else:
            story.say("No agent runs any more. This window may be closed.")
        if ending.outcome != COMPLETE:
            return CUT_SHORT
        return FAILED if any(one.result is Result.FAIL for one in found.criteria()) else WENT_WELL

    # --- before the agent -------------------------------------------------------------------

    def _prepare(self) -> BuildStamp:
        """What must be so before an agent is started; the stamp of the bundle it is started from."""
        found, story = self.found, self.story
        if not self._around.step_back():
            story.say("this window's program could not be put below normal priority")
        story.say("checking the bundle...")
        found.stamp = stamp = checked_bundle(self._around.bundle())
        story.say(f"the bundle is whole: {stamp.version} @ {stamp.commit}")
        story.note(f"interpreter {sys.executable}, path {sys.path}")
        found.baseline = self._baseline()
        self._legacy.logs.read()
        found.take_log(self._legacy.logs)
        since = self._around.now() - BEFORE
        found.legacy_before = [rate for at, rate in capture_rates(found.lines) if at >= since] or [found.baseline]
        memory = self._around.memory.read(PROGRAMS)
        found.record.note_programs_before(memory)
        free, needed = found.record.free_mb_before, self._options.floors.free_mb_to_start
        if free is not None and free < needed:
            raise CheckAbortedError(f"only {free} MB of memory is free, {needed} wanted")
        return stamp

    def _baseline(self) -> float:
        """The legacy bot's usual capture rate, from minutes of farming that this check has seen end."""
        patience, floor = self._options.patience, self._options.floors.healthy_rate
        first = Deadline.after(patience.legacy_s, self._clock)
        while self._legacy.status() is None:
            if first.expired:
                raise CheckAbortedError("the legacy bot's status page does not answer")
            sleep(patience.look_s, clock=self._clock)
        self.story.say("waiting for two minutes of farming with a healthy capture rate...")
        deadline = Deadline.after(patience.farming_s, self._clock)
        quiet = QuietMinutes(floor, self._clock, self.story.say)
        while not deadline.expired:
            rate = quiet.look(self._legacy.status())
            if rate is not None:
                return rate
            sleep(patience.look_s, clock=self._clock)
        raise CheckAbortedError(
            f"the legacy bot did not farm for two minutes with {floor:.0f} images a second or more"
            f" within {patience.farming_s / SECONDS_PER_MINUTE:.0f} minutes"
        )

    # --- with the agent ---------------------------------------------------------------------

    def _watch_with_the_agent(self, stamp: BuildStamp) -> None:
        found, root = self.found, self._around.bundle()
        plan = plan_child(self._options)
        try:
            check_again(root, stamp)
        except BundleError as exc:
            raise CheckAbortedError("the bundle was changed since it was checked", str(exc)) from None
        plan.folder.make()
        page = AgentPage(plan.address, default_resolver(plan.folder.root), plan.settings.api.token)
        reader = EventReader(page)
        self.story.say(f"starting the agent, watch-only, on {plan.address}...")
        found.agent_started_at, began = self._around.now(), self._clock.now()
        try:
            with self._around.start(plan, plan.folder.log_file.with_name("console.log")) as child:
                self._watch(child, page, reader, began)
        finally:
            if found.agent_gone is not None:  # there was one
                reader.stop(STREAM_ENDS_WITHIN_S)
                self._collect(plan.folder, reader)

    def _watch(self, child: Child, page: AgentPage, reader: EventReader, began: float) -> None:
        """The time with the agent, and its end, which is the same whatever led to it."""
        found, within_s = self.found, GONE_WITHIN_S
        watch = Watch(self._options, self._around, found, self.story, self._legacy)
        try:
            watch.until_it_watches(child, page, reader)
            found.watching_from, watched = self._around.now(), self._clock.now()
            self.story.say(f"the agent watches and cannot send input; {self._options.minutes:g} minutes to go")
            try:
                watch.for_the_length(child, page, reader, self._serve_interim)
            finally:
                found.watched_s = self._clock.now() - watched
            within_s = STOPS_WITHIN_S
        finally:
            self._interrupts.ignore()  # from here on nothing cuts it short
            found.watched_until = self._around.now()
            self._end(child, page, within_s, began)

    def _end(self, child: Child, page: AgentPage, within_s: float, began: float) -> None:
        """The agent's end: asked for, waited for, and forced when it does not come, whatever goes wrong here."""
        found, code = self.found, child.exit_code
        try:
            found.record.note_use(child.use(), self._clock.now() - began)
            if code is None:
                page.stop()
                child.wait(within_s)
                code = child.exit_code
        except (MapleError, OSError) as exc:
            self.story.note(f"the agent could not be asked to stop: {exc}")
        finally:
            found.agent_exit_code, found.agent_forced = code, code is None
            found.agent_gone = child.end()
        said = "it did not end by itself and was ended" if code is None else f"exit code {code}"
        self.story.say(f"the agent has ended ({said})")

    def _collect(self, folder: DataFolder, reader: EventReader) -> None:
        """What the two have written meanwhile. Nothing here may hide why the check ended."""
        found = self.found
        if found.agent_gone:  # not while it could still weigh on the legacy bot, which reads its whole log for this
            self._legacy.logs.read()
        found.take_log(self._legacy.logs)
        log = AgentLog(folder.log_file, found.agent_started_at or found.started_at)
        log.read()
        found.sightings = together(reader.sightings, log.sightings(found.watched_until or found.started_at))
        found.damaged_records, found.log_was_there = log.damaged, bool(log.records)
        found.lost_events, found.event_connections = reader.lost_events, reader.connections
        found.damaged_events = reader.damaged
        self.story.serve(AGENT_LOG, served_log(log.records, FULL_LOGS_ARE))
        if not log.records:
            self.story.say("the agent wrote no log: console.log beside the full log has what it said")

    # --- what is written --------------------------------------------------------------------

    def _serve_summary(self, ending: Ending) -> None:
        found = self.found
        found.written_at, found.outcome, found.reason = self._around.now(), ending.outcome, ending.reason
        self.story.serve(SUMMARY, json.dumps(summarize(found, FULL_LOGS_ARE), indent=1, allow_nan=False))

    def _serve_interim(self) -> None:
        """The summary so far, in case the window is closed: then it stays RUNNING and grows old."""
        self.found.take_log(self._legacy.logs)
        self._serve_summary(Ending(RUNNING, "it goes on"))
