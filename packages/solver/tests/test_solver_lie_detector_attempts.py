"""The attempts at one Lie Detector, the watch after an answer and the watch while a human answers.

``run_attempts`` is driven by a scripted caller (the steps it hands out are recorded, the readings
and outcomes are the script's) on a ``FakeClock``; the watches look at recorded pictures.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_solver.lie_detector.attempts import (
    ANSWER_BUDGET_S,
    FIND_PANEL_S,
    GONE_FOR_S,
    MAX_ATTEMPTS,
    MAX_RELOCATIONS,
    AttemptReading,
    HumanWatch,
    Note,
    Outcome,
    OutcomeSeen,
    OutcomeWatch,
    Verdict,
    farthest_corner,
    run_attempts,
    shown_panel,
    slice_deadline,
    strip_shows,
)
from maple_solver.lie_detector.panel import MATCH_THRESHOLD, PanelFinder
from maple_solver.lie_detector.pass_notice import PassNotice
from maple_vision.assets.registry import AssetRegistry, Decode

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "lie_detector"
AT = (403, 310)
NEXT = (80, 500)
READ_S = 2.5
RIGHT = AttemptReading("PacPin", 1.0, 70, "frames")


class Steps:
    """A scripted caller: records every step it is handed, answers from its script."""

    def __init__(
        self,
        clock: FakeClock,
        readings: Iterable[AttemptReading | None],
        *,
        panels: Iterable[tuple[int, int] | None] = (),
        outcomes: Iterable[Outcome] = (),
        on_screen: Iterable[bool] = (),
        read_s: float = READ_S,
    ) -> None:
        self.clock = clock
        self.readings = iter(readings)
        self.panels = iter(panels)
        self.outcomes = iter(outcomes)
        self.on_screen = iter(on_screen)
        self.read_s = read_s
        self.calls: list[tuple] = []

    def park_cursor(self, at):
        self.calls.append(("park", at))

    def read(self, at, attempt, until):
        self.calls.append(("read", at, attempt, round(until, 6)))
        self.clock.advance(self.read_s)
        return next(self.readings)

    def find_panel(self, until):
        self.calls.append(("find", round(until, 6)))
        return next(self.panels)

    def panel_on_screen(self, at):
        self.calls.append(("on_screen", at))
        return next(self.on_screen, True)

    def enter(self, answer, at, *, clear):
        self.calls.append(("enter", answer, at, clear))

    def outcome(self):
        self.calls.append(("outcome",))
        return next(self.outcomes)

    def note(self, note, data):
        self.calls.append(("note", note, data))

    def notes(self):
        return [call[1] for call in self.calls if call[0] == "note"]

    def kinds(self):
        return [call[0] for call in self.calls]


def _run(steps, at=AT, **kwargs):
    return run_attempts(at, steps, clock=steps.clock, **kwargs)


def test_a_right_first_answer_is_read_typed_checked_and_passed():
    clock = FakeClock(100.0)
    steps = Steps(clock, [RIGHT], outcomes=[Outcome(passed=True, next_panel=None)])
    assert _run(steps) is Verdict.PASSED
    assert steps.calls == [
        ("park", AT),
        ("read", AT, 1, round(100.0 + ANSWER_BUDGET_S / MAX_ATTEMPTS, 6)),
        (
            "note",
            Note.READING,
            {
                "attempt": 1,
                "panel": [403, 310],
                "answer": "PacPin",
                "confidence": 1.0,
                "frames": 70,
                "why": "frames",
                "left_s": ANSWER_BUDGET_S - READ_S,
            },
        ),
        ("on_screen", AT),
        ("enter", "PacPin", AT, False),
        ("park", AT),
        ("outcome",),
        ("note", Note.PASSED_ANSWER, {"attempt": 1, "answer": "PacPin"}),
    ]


def test_a_wrong_answer_brings_the_next_attempt_on_the_new_panel_with_the_box_cleared():
    clock = FakeClock()
    wrong = AttemptReading("Papyra", 2 / 3, 70, "frames")
    steps = Steps(clock, [wrong, RIGHT], outcomes=[Outcome(passed=False, next_panel=NEXT), Outcome(True, None)])
    assert _run(steps) is Verdict.PASSED
    reads = [call for call in steps.calls if call[0] == "read"]
    assert [(call[1], call[2]) for call in reads] == [(AT, 1), (NEXT, 2)]
    assert [call for call in steps.calls if call[0] == "enter"] == [
        ("enter", "Papyra", AT, False),
        ("enter", "PacPin", NEXT, True),
    ]
    assert ("note", Note.WRONG, {"attempt": 1, "next_panel": [80, 500]}) in steps.calls
    assert ("note", Note.PASSED_ANSWER, {"attempt": 2, "answer": "PacPin"}) in steps.calls
    reading_notes = [call[2] for call in steps.calls if call[0] == "note" and call[1] is Note.READING]
    assert reading_notes[1]["confidence"] == round(2 / 3, 3) or reading_notes[0]["confidence"] == 0.667


def test_four_wrong_answers_fail_without_a_fifth():
    clock = FakeClock()
    places = [(10 * n, 20 * n) for n in range(1, 5)]
    outcomes = [Outcome(False, place) for place in places]
    steps = Steps(clock, [RIGHT] * 6, outcomes=outcomes, read_s=1.0)
    assert _run(steps) is Verdict.FAILED
    assert steps.kinds().count("enter") == MAX_ATTEMPTS
    assert Note.GAVE_UP not in steps.notes()
    assert [call[2] for call in steps.calls if call[0] == "read"] == [1, 2, 3, 4]


def test_no_panel_after_a_wrong_answer_gives_up():
    steps = Steps(FakeClock(), [RIGHT], outcomes=[Outcome(False, None)])
    assert _run(steps) is Verdict.FAILED
    assert steps.calls[-1] == ("note", Note.GAVE_UP, {"attempt": 2, "relocations": 0})


def test_a_panel_gone_before_a_single_reading_and_not_back_is_a_false_alarm():
    clock = FakeClock()
    steps = Steps(clock, [None], panels=[None])
    assert _run(steps) is Verdict.FALSE_ALARM
    assert steps.calls[-2:] == [("find", READ_S + FIND_PANEL_S), ("note", Note.FALSE_ALARM, {"attempt": 1})]


def test_no_panel_at_all_is_a_false_alarm_and_nothing_is_done():
    steps = Steps(FakeClock(), [])
    assert run_attempts(None, steps, clock=steps.clock) is Verdict.FALSE_ALARM  # type: ignore[arg-type]
    assert steps.calls == [("note", Note.FALSE_ALARM, {"attempt": 1})]


def test_finding_the_panel_again_costs_no_attempt():
    clock = FakeClock()
    steps = Steps(clock, [None] * 5 + [RIGHT], panels=[AT] * 5, outcomes=[Outcome(True, None)])
    assert _run(steps) is Verdict.PASSED
    assert [call[2] for call in steps.calls if call[0] == "read"] == [1] * 6
    assert [call for call in steps.calls if call[0] == "enter"] == [("enter", "PacPin", AT, False)]


def test_endless_relocations_give_up():
    steps = Steps(FakeClock(), [None] * 20, panels=[AT] * 20, read_s=0.1)
    assert _run(steps) is Verdict.FAILED
    assert steps.calls[-1] == ("note", Note.GAVE_UP, {"attempt": 1, "relocations": MAX_RELOCATIONS + 1})
    assert steps.kinds().count("find") == MAX_RELOCATIONS + 1


def test_the_time_running_out_gives_up():
    clock = FakeClock()
    steps = Steps(clock, [AttemptReading("ab", 0.3, 20, "time")] * 30, read_s=10.0)
    assert _run(steps) is Verdict.FAILED
    assert clock.now() >= ANSWER_BUDGET_S
    assert steps.notes()[-1] is Note.GAVE_UP
    assert steps.kinds().count("enter") == 0


def test_a_reading_too_short_to_be_an_answer_is_not_typed_and_the_same_captcha_is_read_again():
    steps = Steps(FakeClock(), [AttemptReading("ab", 0.1, 20, "time"), RIGHT], outcomes=[Outcome(True, None)])
    assert _run(steps) is Verdict.PASSED
    assert [call[2] for call in steps.calls if call[0] == "read"] == [1, 1]
    assert [call[1] for call in steps.calls if call[0] == "enter"] == ["PacPin"]
    assert steps.notes().count(Note.READING) == 2


def test_nothing_is_typed_once_the_panel_has_gone():
    clock = FakeClock()
    steps = Steps(clock, [RIGHT], on_screen=[False], panels=[None])
    assert _run(steps) is Verdict.FAILED
    assert "enter" not in steps.kinds()
    assert steps.notes() == [Note.READING, Note.PANEL_GONE_BEFORE_TYPING, Note.GAVE_UP]
    assert ("find", READ_S + FIND_PANEL_S) in steps.calls
    assert steps.calls[-1] == ("note", Note.GAVE_UP, {"attempt": 1, "relocations": 1})


def test_a_panel_found_again_after_it_went_before_typing_is_read_again():
    steps = Steps(FakeClock(), [RIGHT, RIGHT], on_screen=[False, True], panels=[NEXT], outcomes=[Outcome(True, None)])
    assert _run(steps) is Verdict.PASSED
    assert [call[1] for call in steps.calls if call[0] == "read"] == [AT, NEXT]


def test_the_cursor_is_parked_before_the_first_reading_and_after_each_answer():
    steps = Steps(FakeClock(), [RIGHT, RIGHT], outcomes=[Outcome(False, NEXT), Outcome(True, None)])
    _run(steps)
    order = [kind for kind in steps.kinds() if kind in ("park", "read", "enter", "outcome")]
    assert order == ["park", "read", "enter", "park", "outcome", "read", "enter", "park", "outcome"]
    assert [call[1] for call in steps.calls if call[0] == "park"] == [AT, AT, NEXT]


def test_each_reading_gets_its_share_of_the_time_left():
    clock = FakeClock()
    steps = Steps(clock, [RIGHT] * 4, outcomes=[Outcome(False, NEXT)] * 4, read_s=5.0)
    _run(steps, budget_s=40.0)
    untils = [call[3] for call in steps.calls if call[0] == "read"]
    assert untils == [round(until, 6) for until in (10.0, 5.0 + 35.0 / 3, 10.0 + 30.0 / 2, 15.0 + 25.0)]


def test_the_share_of_the_time_left():
    assert slice_deadline(140.0, 1, 100.0) == 110.0  # 40 s left over 4 tries
    assert slice_deadline(140.0, 3, 100.0) == 120.0  # over the last 2
    assert slice_deadline(140.0, 4, 100.0) == 140.0  # the last try gets all of it
    assert slice_deadline(90.0, 2, 100.0) == 100.0  # past the deadline: no time
    assert slice_deadline(140.0, 7, 100.0) == 140.0  # past the last try: all of it


def test_the_verdicts_and_notes_are_the_records_words():
    assert [verdict.value for verdict in Verdict] == ["passed", "failed", "false_alarm"]
    assert Note.PANEL_GONE_BEFORE_TYPING == "panel_gone_before_typing"


# --- the watches, on recorded pictures ---------------------------------------------------------


@pytest.fixture(scope="module")
def notice() -> PassNotice:
    registry = AssetRegistry.from_dir(ROOT / "assets")
    entry = registry.entry_for_file("ui/dialog/lie_detector_passed_text.png")
    assert entry is not None
    sprites = [registry.load("ui.macro.btok_normal"), registry.load("ui.macro.btok_mouseover")]
    return PassNotice(registry.load(entry.id, decode=Decode.COLOUR), sprites)


@pytest.fixture(scope="module")
def panels() -> PanelFinder:
    return PanelFinder()


def _scene(seed=0):
    return np.random.default_rng(seed).integers(0, 120, (768, 1366, 3), dtype=np.uint8)


def _with(frame, name, at):
    crop = cv2.imread(str(FIX / name))
    assert crop is not None
    out = frame.copy()
    out[at[1] : at[1] + crop.shape[0], at[0] : at[0] + crop.shape[1]] = crop
    return out


EMPTY = _scene()
PANEL = _with(EMPTY, "panel_58s.jpg", (380, 290))  # the classic box at (403, 310)
MOVED = _with(EMPTY, "panel_58s.jpg", (57, 480))  # ... at (80, 500)
NOTICE = _with(EMPTY, "passed_notice_real.png", (470, 290))  # its OK button at (683, 427)
BOTH = _with(MOVED, "passed_notice_real.png", (470, 100))  # a panel and the notice, OK at (683, 237)


def _near(point, expected, slack=2):
    return point is not None and abs(point[0] - expected[0]) <= slack and abs(point[1] - expected[1]) <= slack


def test_the_watch_after_an_answer_sees_the_notice_a_new_panel_or_nothing(panels, notice):
    watch = OutcomeWatch(panels, notice)
    seen = watch.look(NOTICE)
    assert seen is not None
    assert _near(seen.ok_button, (683, 427))
    assert seen.next_panel is None
    seen = watch.look(MOVED)
    assert seen is not None
    assert seen.ok_button is None
    assert _near(seen.next_panel, (80, 500))
    assert watch.look(EMPTY) is None


def test_the_notice_comes_before_a_panel_on_the_same_frame(panels, notice):
    seen = OutcomeWatch(panels, notice).look(BOTH)
    assert isinstance(seen, OutcomeSeen)
    assert _near(seen.ok_button, (683, 237))


def test_a_panel_is_shown_at_the_following_bar(panels):
    match = shown_panel(panels, PANEL)
    assert match is not None
    assert match.score >= MATCH_THRESHOLD
    assert shown_panel(panels, EMPTY) is None
    assert strip_shows(PANEL, match.at)
    assert not strip_shows(EMPTY, match.at)


def test_the_human_watch_follows_the_strip_while_the_panel_shows(panels, notice):
    clock = FakeClock()
    watch = HumanWatch(panels, notice, (403, 310), clock=clock)
    look = watch.look(PANEL)
    assert look.at == (403, 310)
    assert look.crop is not None
    assert look.crop.shape == (48, 192, 3)
    assert not look.over
    assert look.ok_button is None


def test_the_human_watch_finds_a_panel_that_moved(panels, notice):
    clock = FakeClock()
    watch = HumanWatch(panels, notice, (403, 310), clock=clock)
    look = watch.look(MOVED)
    assert _near(look.at, (80, 500))
    assert look.crop is not None
    unknown = HumanWatch(panels, notice, None, clock=clock)
    assert _near(unknown.look(PANEL).at, (403, 310))


def test_the_human_watch_ends_at_the_pass_notice(panels, notice):
    watch = HumanWatch(panels, notice, (403, 310), clock=FakeClock())
    look = watch.look(NOTICE)
    assert look.over
    assert look.at is None
    assert _near(look.ok_button, (683, 427))


def test_the_human_watch_ends_once_no_panel_has_shown_for_a_while(panels, notice):
    clock = FakeClock()
    watch = HumanWatch(panels, notice, (403, 310), clock=clock)
    clock.advance(1.0)
    assert not watch.look(PANEL).over  # seen at 1.0
    clock.advance(GONE_FOR_S - 0.01)
    assert not watch.look(EMPTY).over
    clock.advance(0.01)
    look = watch.look(EMPTY)
    assert look.over
    assert look.ok_button is None
    assert look.crop is None


@pytest.mark.parametrize(
    ("strip", "farthest"),
    [
        ((10.0, 10.0), "bottom_right"),
        ((1300.0, 700.0), "top_left"),
        ((1300.0, 20.0), "bottom_left"),
        ((5.0, 700.0), "top_right"),
    ],
)
def test_the_cursor_goes_to_the_corner_farthest_from_the_strip(strip, farthest):
    corners = [
        ("top_left", (50, 50)),
        ("top_right", (1316, 50)),
        ("bottom_left", (50, 718)),
        ("bottom_right", (1316, 718)),
    ]
    assert farthest_corner(strip, corners) == farthest


def test_of_corners_equally_far_the_first_is_taken():
    corners = [("a", (0, 0)), ("b", (10, 0)), ("c", (5, 5))]
    assert farthest_corner((5.0, 0.0), corners) == "a"


# --- cases added after breaking the code (a change each of these catches survived the tests above) ---


def test_the_shortest_answer_is_typed():
    shortest = AttemptReading("abc", 1.0, 70, "frames")
    steps = Steps(FakeClock(), [shortest], outcomes=[Outcome(True, None)])
    assert _run(steps) is Verdict.PASSED
    assert [call[1] for call in steps.calls if call[0] == "enter"] == ["abc"]


def test_the_time_left_is_noted_to_a_tenth_of_a_second():
    steps = Steps(FakeClock(), [RIGHT], outcomes=[Outcome(True, None)], read_s=2.46)
    _run(steps)
    note = next(call[2] for call in steps.calls if call[0] == "note" and call[1] is Note.READING)
    assert note["left_s"] == 52.5


def test_the_solve_stops_as_the_deadline_is_reached():
    clock = FakeClock()
    steps = Steps(clock, [AttemptReading("ab", 0.3, 20, "time")] * 5, read_s=10.0)
    assert _run(steps, budget_s=10.0) is Verdict.FAILED
    assert steps.kinds().count("read") == 1
    assert steps.calls[-1] == ("note", Note.GAVE_UP, {"attempt": 1, "relocations": 0})


def test_a_fading_panel_is_followed_before_it_is_bright_enough_to_be_detected(panels):
    alpha = 0.35  # a panel fading in: 0.79 on this frame, between the following and the detection bars
    frame = (PANEL.astype(np.float32) * alpha + EMPTY.astype(np.float32) * (1 - alpha)).astype(np.uint8)
    match = shown_panel(panels, frame)
    assert match is not None
    assert MATCH_THRESHOLD <= match.score < 0.82
