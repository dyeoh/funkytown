"""The attempts at one text Lie Detector: what to do next, and what each frame of the outcome says.

Observed flow (Maple, 2026-11-29): a wrong answer brings a new captcha in a new panel (new tint,
new position, "Ntimes left"); the countdown carries on across attempts; a right answer closes
the panel and shows "You have successfully passed the Lie Detector test." with an OK button.

The game gives ONE 60 s countdown for all four tries (a wrong answer shows a new captcha, the
clock keeps running); the countdown running out and a fourth wrong answer both mean the Room of
Truth. Detection, typing and the outcome wait come out of the margin.

Each attempt:

1. Read the strip of the panel over many frames (``strips.StripReading``).
2. Click the answer box under the strip, type the answer, press Enter.
3. The pass notice: click OK, passed. A panel again (anywhere): the next attempt on it. Neither
   for a while: not a pass.

``run_attempts`` decides; the caller does every step it is handed (``AttemptSteps``): it reads,
types, clicks, parks the cursor, waits and records. Nothing here sends input, sleeps or reads
the screen. Ported from the legacy ``src/game/lie_detector.py`` (``LieDetectorSolver``); the
parity tests in ``tests/parity/test_lie_detector_parity.py`` hold it to that code.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum
from typing import Any, NamedTuple, Protocol

from maple_core.timing import Clock
from numpy.typing import NDArray

from ..captcha.answer import MIN_ANSWER_LEN
from ..captcha.reader import crop_strip
from .panel import MATCH_THRESHOLD, STRIP_THRESHOLD, PanelAt, PanelFinder, PanelMatch, strip_box, strip_score
from .pass_notice import PassNotice, Point

Picture = NDArray[Any]

ANSWER_BUDGET_S = 55.0  # from the solver's start, all attempts together
MAX_ATTEMPTS = 4
MAX_RELOCATIONS = 8  # finds of the panel again (which cost no attempt) per solve
FIND_PANEL_S = 3.0  # time to find the panel again before giving up
GONE_FOR_S = 2.5  # no panel this long while a human answers: the watch is over
CONFIDENCE_DIGITS = 3
SECONDS_DIGITS = 1


class Verdict(StrEnum):
    """How a solve ended. ``FALSE_ALARM``: gone before one reading and not back, so not a real panel."""

    PASSED = "passed"
    FAILED = "failed"
    FALSE_ALARM = "false_alarm"


class Note(StrEnum):
    """What ``run_attempts`` notes for the session record, with the data of each (``AttemptSteps.note``)."""

    FALSE_ALARM = "false_alarm"  # attempt
    GAVE_UP = "gave_up"  # attempt, relocations
    READING = "reading"  # attempt, panel, answer, confidence, frames, why, left_s
    PANEL_GONE_BEFORE_TYPING = "panel_gone_before_typing"  # attempt
    PASSED_ANSWER = "passed_answer"  # attempt, answer: a verified training label
    WRONG = "wrong"  # attempt, next_panel


class AttemptReading(NamedTuple):
    """One reading of an attempt: the answer to type, its confidence, the frames read and why the reading ended.

    ``confidence`` is the share of the networks that read the vote.
    """

    answer: str
    confidence: float
    frames: int
    why: str


class Outcome(NamedTuple):
    """What followed an answer: passed, or not, with the next panel's top-left (None when no panel came)."""

    passed: bool
    next_panel: PanelAt | None


class AttemptSteps(Protocol):
    """What the caller does for ``run_attempts``: each call is a step it is handed, done before it returns."""

    def park_cursor(self, at: PanelAt) -> None:
        """Move the cursor off the strip of the panel at ``at`` (a failure is the caller's to log)."""
        ...

    def read(self, at: PanelAt, attempt: int, until: float) -> AttemptReading | None:
        """Read the strip of the panel at ``at`` until ``until`` (clock time); None: it left, or too few frames."""
        ...

    def find_panel(self, until: float) -> PanelAt | None:
        """The panel's top-left, looked for until ``until``; None when none showed."""
        ...

    def panel_on_screen(self, at: PanelAt) -> bool:
        """True when the newest frame still shows the strip at ``at`` (or there is no frame to tell by)."""
        ...

    def enter(self, answer: str, at: PanelAt, *, clear: bool) -> None:
        """Click the answer box of the panel at ``at``, clear it if ``clear``, type ``answer`` and press Enter."""
        ...

    def outcome(self) -> Outcome:
        """Wait for what follows the answer: the pass notice (closed by the caller) or a new panel."""
        ...

    def note(self, note: Note, data: dict[str, object]) -> None:
        """Record ``note`` with ``data`` (field names and values as the session record holds them)."""
        ...


def run_attempts(
    at: PanelAt | None, steps: AttemptSteps, *, clock: Clock, budget_s: float = ANSWER_BUDGET_S
) -> Verdict:
    """Answer the panel found at ``at`` within ``budget_s``: up to ``MAX_ATTEMPTS`` answers, read, typed, checked.

    ``at`` is None when the panel that was detected is no longer found: it is looked for again first.

    A reading lost to a panel that moved costs no attempt: the panel is looked for again, up to
    ``MAX_RELOCATIONS`` times. A reading too short to be an answer is not typed (the game has not
    counted a try) and the same captcha is read again. An answer is never typed once the panel
    has gone. ``FALSE_ALARM``: the panel went before a single reading and did not come back.
    """
    return _Attempts(at, steps, clock, clock.now() + budget_s).run()


class _Attempts:
    """The state of one ``run_attempts``: the panel's place, the attempt, the relocations and the time left."""

    def __init__(self, at: PanelAt | None, steps: AttemptSteps, clock: Clock, deadline: float) -> None:
        self.at = at
        self.steps = steps
        self.clock = clock
        self.deadline = deadline
        self.attempt = 1
        self.relocations = 0
        self.read_any = False

    def run(self) -> Verdict:
        if self.at is not None:
            self.steps.park_cursor(self.at)
        while self.attempt <= MAX_ATTEMPTS:
            at = self._panel_to_read()
            if isinstance(at, Verdict):
                return at
            reading = self.steps.read(at, self.attempt, slice_deadline(self.deadline, self.attempt, self.clock.now()))
            if reading is None:
                self._relocate()  # lost the panel mid-reading: only answers use up attempts
                continue
            verdict = self._answer(at, reading)
            if verdict is not None:
                return verdict
        return Verdict.FAILED

    def _panel_to_read(self) -> PanelAt | Verdict:
        """The panel to read next, or the verdict when the solve is over before the next reading."""
        if self.at is None and not self.read_any:
            self.steps.note(Note.FALSE_ALARM, {"attempt": self.attempt})
            return Verdict.FALSE_ALARM
        if self.at is None or self.clock.now() >= self.deadline or self.relocations > MAX_RELOCATIONS:
            self.steps.note(Note.GAVE_UP, {"attempt": self.attempt, "relocations": self.relocations})
            return Verdict.FAILED
        return self.at

    def _relocate(self) -> None:
        self.relocations += 1
        self.at = self.steps.find_panel(self.clock.now() + FIND_PANEL_S)

    def _answer(self, at: PanelAt, reading: AttemptReading) -> Verdict | None:
        """Type ``reading``'s answer if it is one and the panel still shows; PASSED, or None to go on."""
        self.read_any = True
        this_attempt = self.attempt  # the strips of this reading are recorded under it
        self.steps.note(Note.READING, _reading_data(this_attempt, at, reading, self.deadline - self.clock.now()))
        if len(reading.answer) < MIN_ANSWER_LEN:
            return None  # nothing typed: the game has not counted a try, read the same captcha again
        if not self.steps.panel_on_screen(at):
            # it closed during the last frames of the reading: never type into the game itself
            self.steps.note(Note.PANEL_GONE_BEFORE_TYPING, {"attempt": this_attempt})
            self._relocate()
            return None
        self.attempt += 1
        self.steps.enter(reading.answer, at, clear=this_attempt > 1)
        self.steps.park_cursor(at)  # the answer box is where the pass notice appears: leave nothing on it
        passed, self.at = self.steps.outcome()
        if passed:
            self.steps.note(Note.PASSED_ANSWER, {"attempt": this_attempt, "answer": reading.answer})
            return Verdict.PASSED
        next_panel = None if self.at is None else list(self.at)
        self.steps.note(Note.WRONG, {"attempt": this_attempt, "next_panel": next_panel})
        return None


def _reading_data(attempt: int, at: PanelAt, reading: AttemptReading, left_s: float) -> dict[str, object]:
    return {
        "attempt": attempt,
        "panel": list(at),
        "answer": reading.answer,
        "confidence": round(reading.confidence, CONFIDENCE_DIGITS),
        "frames": reading.frames,
        "why": reading.why,
        "left_s": round(left_s, SECONDS_DIGITS),
    }


def slice_deadline(deadline: float, attempt: int, now: float) -> float:
    """The share of the time left for ``attempt``: the rest split over the attempts still to come."""
    attempts_left = MAX_ATTEMPTS - attempt + 1
    return now + max(0.0, deadline - now) / max(1, attempts_left)


class OutcomeSeen(NamedTuple):
    """What a frame after an answer shows: the pass notice's OK button (a pass) or a new panel (a wrong answer)."""

    ok_button: Point | None
    next_panel: PanelAt | None


class OutcomeWatch:
    """Looks at the frames after an answer for the pass notice, then for a panel."""

    def __init__(self, panels: PanelFinder, notice: PassNotice) -> None:
        self._panels = panels
        self._notice = notice

    def look(self, frame: Picture) -> OutcomeSeen | None:
        """The pass notice's OK button, else a panel at the following bar (``MATCH_THRESHOLD``), else None."""
        ok_button = self._notice.find(frame)
        if ok_button is not None:
            return OutcomeSeen(ok_button, None)
        match = shown_panel(self._panels, frame)
        if match is not None:
            return OutcomeSeen(None, match.at)
        return None


def shown_panel(panels: PanelFinder, frame: Picture) -> PanelMatch | None:
    """The panel on ``frame`` when it scores at least ``MATCH_THRESHOLD`` (the bar for a panel being followed)."""
    match = panels.find(frame)
    if match.score >= MATCH_THRESHOLD:
        return match
    return None


def strip_shows(frame: Picture, at: PanelAt) -> bool:
    """True when the strip of a panel at ``at`` shows on ``frame`` (``STRIP_THRESHOLD``)."""
    return strip_score(frame, at) >= STRIP_THRESHOLD


class HumanLook(NamedTuple):
    """One frame while a human answers: the panel and its strip, or the pass notice's OK button.

    ``over``: the watch is over (the pass notice showed, or no panel for ``GONE_FOR_S``).
    """

    at: PanelAt | None
    crop: Picture | None
    ok_button: Point | None
    over: bool


class HumanWatch:
    """Follows a panel the solver could not pass while a human answers it, until the pass notice or until it is gone.

    The panel is followed by its strip; when the strip does not show it is looked for anywhere.
    While a panel shows, its strip is kept. With no panel, a pass notice ends the watch (the
    caller closes it), and so does ``GONE_FOR_S`` without a panel. Time comes from ``clock``,
    read when the watch is made, when a panel shows and after the notice was looked for.
    """

    def __init__(self, panels: PanelFinder, notice: PassNotice, at: PanelAt | None, *, clock: Clock) -> None:
        self._panels = panels
        self._notice = notice
        self._clock = clock
        self.at = at
        self.last_seen = clock.now()

    def look(self, frame: Picture) -> HumanLook:
        """Take one frame."""
        if self.at is None or not strip_shows(frame, self.at):
            match = shown_panel(self._panels, frame)
            self.at = None if match is None else match.at
        if self.at is not None:
            self.last_seen = self._clock.now()
            return HumanLook(self.at, crop_strip(frame, strip_box(self.at)), None, over=False)
        ok_button = self._notice.find(frame)
        if ok_button is not None:
            return HumanLook(None, None, ok_button, over=True)
        return HumanLook(None, None, None, over=self._clock.now() - self.last_seen >= GONE_FOR_S)


def farthest_corner(strip: tuple[float, float], corners: Sequence[tuple[str, tuple[float, float]]]) -> str:
    """The name of the corner farthest from ``strip`` (both in one coordinate system); the first of equals wins.

    The cursor is parked there: its hand hid a letter of the strip for a whole reading (Maple
    2026-12-09: the last click on the notice was where the strip then opened).
    """
    strip_x, strip_y = strip

    def distance(corner: tuple[str, tuple[float, float]]) -> float:
        corner_x, corner_y = corner[1]
        return (corner_x - strip_x) ** 2 + (corner_y - strip_y) ** 2

    return max(corners, key=distance)[0]
