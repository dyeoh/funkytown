"""The recorded pictures, the simulated game and the comparisons the Lie Detector parity tests and the live check share.

No pytest here: ``tests/live/solver/lie_detector_check.py`` runs on a VM with plain Python.

The real data are the pictures in ``tests/fixtures/lie_detector`` (and ``meso_cap``): eight
recorded panels (five classic looks, three of the taller panel with the cursor on its strip),
three recorded pass notices (the text captcha's, the same with the cursor on its OK button,
Violetta's), the four recorded strip runs, whole game frames and pictures that are not a panel
(a wall of damage numbers, the Room of Truth, minigame windows, meso banners). Each is put on a
few backgrounds and at a few places, the way the game draws it over a map.

Three kinds of comparison, each returning a list of differences (empty when legacy and new agree
in every number):

* ``panel_differences``: the panel, its score and top-left, the one-spot score, the strip score,
  the strip box and the click point, at the found spot and around it;
* ``notice_differences``: the pass notice's OK button in the whole frame and in regions, the text
  line, the OK sprite, and the check made before a click;
* ``flow_differences``: a whole solve (or a human's answer) against ``SimGame``, a stand-in for
  the game client and the input driver that reacts to clicks and typing as the game does. Both
  sides run on the same simulated time from 0: the same outcome, printed lines, recorded
  sessions (events with their times, strips, screenshots), input events with their times, and
  what the game saw typed.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lie_detector"
MESO = ROOT / "tests" / "fixtures" / "meso_cap"
CLIENT_H, CLIENT_W = 768, 1366

# panel picture -> the classic box's top-left inside it (tests/test_lie_detector.py)
PANELS = {
    "panel_58s.jpg": (23, 20),  # Maple2: blue panel, yellow text, yellow-green strip
    "panel_10s.jpg": (23, 20),
    "panel_green.jpg": (20, 20),  # Maple: green panel, red text, dark strip
    "panel_tan.jpg": (20, 20),  # Maple: tan panel, purple text, cyan strip, "Ntimes left"
    "panel_red.jpg": (20, 20),  # Maple: red panel, blue text, white strip
    "panel_tall_cursor_1.png": (20, 44),  # Maple 2026-12-09: the countdown row, the cursor on the strip
    "panel_tall_cursor_2.png": (21, 45),
    "panel_tall_cursor_3.png": (20, 45),
}
PANEL_PLACES = ((380, 290), (1060, 20), (60, 480), (352, 395), (700, 27))
GAME_FRAMES = (
    "starburst_round.jpg",
    "starburst_round_covered.jpg",
    "starburst_green.jpg",
    "starburst_pink.jpg",
    "starburst_covered.jpg",
    "starburst_countdown09.jpg",
    "starburst_neg_effects1.jpg",
    "starburst_neg_effects2.jpg",
    "starburst_neg_effects3.jpg",
    "starburst_neg_game_menu.jpg",
    "starburst_neg_jail.jpg",
)
NOT_PANELS = (
    "damage_wall.jpg",
    "room_of_truth.jpg",
    "figure_round_play.jpg",
    "figure_standby_window.png",
    "violetta_shuffle.png",
    "violetta_answer.png",
    "starburst_lost_over_monsters.jpg",
    "starburst_neg_boss_banner_1.png",
    "passed_notice_real.png",
    "passed_notice_violetta.png",
)
MESO_PICTURES = ("h2.jpg", "h3.jpg", "h28.jpg", "h31.jpg", "h35.jpg", "h36.jpg")

# pass notice picture -> where it is put in the client; its OK button is then centred at (683, 427)
NOTICES = {
    "passed_notice_real.png": (470, 290),
    "passed_notice_cursor_on_ok.png": (470, 290),
    "passed_notice_violetta.png": (480, 320),
}
OK_CENTRE = (683, 427)
NOTICE_SHIFTS = ((0, 0), (453, 171), (-470, -290))
REGIONS = (
    None,
    (341, 192, 1024, 576),  # the middle of the client: the minigame watch's region
    (0, 0, 400, 300),
    (0, 0, 10, 10),  # smaller than the button
    (-50, -50, 2000, 2000),  # past the frame on every side
    (650, 420, 700, 440),  # inside the button
)


def picture(name: str, folder: Path = FIXTURES) -> np.ndarray:
    """A recorded picture (BGR)."""
    image = cv2.imread(str(folder / name))
    assert image is not None, folder / name
    return image


def scene(seed: int) -> np.ndarray:
    """A busy 1366x768 client of random dark pixels."""
    return np.random.default_rng(seed).integers(0, 120, (CLIENT_H, CLIENT_W, 3), dtype=np.uint8)


def flat(level: int) -> np.ndarray:
    """A 1366x768 client of one grey."""
    return np.full((CLIENT_H, CLIENT_W, 3), level, np.uint8)


def paste(frame: np.ndarray, crop: np.ndarray, at: tuple[int, int]) -> np.ndarray:
    """A copy of ``frame`` with ``crop`` put at ``at`` (cut where it runs off the frame)."""
    out = frame.copy()
    x, y = at
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(out.shape[1], x + crop.shape[1]), min(out.shape[0], y + crop.shape[0])
    if x1 > x0 and y1 > y0:
        out[y0:y1, x0:x1] = crop[y0 - y : y1 - y, x0 - x : x1 - x]
    return out


def backgrounds() -> dict[str, np.ndarray]:
    """The backgrounds the recorded pictures are put on: two kinds of noise and two game frames."""
    return {"scene": scene(0), "dark": flat(24), "game": picture("starburst_round.jpg"),
            "effects": picture("starburst_neg_effects2.jpg")}


def panel_frames(grounds: dict[str, np.ndarray] | None = None) -> dict[str, np.ndarray]:
    """Every recorded panel at every place on every background, and the taller one cut off at the top."""
    grounds = backgrounds() if grounds is None else grounds
    frames = {}
    for name, (dx, dy) in PANELS.items():
        crop = picture(name)
        for place in PANEL_PLACES:
            for ground_name, ground in grounds.items():
                frames[f"{name}@{place}/{ground_name}"] = paste(ground, crop, (place[0] - dx, place[1] - dy))
    cut = picture("panel_tall_cursor_1.png")[18:]  # 18 px of its margin cut: its own top edge 3 px under the crop's
    for y in (0, 1, 4, 30):
        frames[f"tall_cut_top@{y}"] = paste(scene(0), cut, (400, y))
    return frames


def not_panel_frames(grounds: dict[str, np.ndarray] | None = None) -> dict[str, np.ndarray]:
    """Frames with no panel: whole game frames, and pictures that are not one on each background."""
    grounds = backgrounds() if grounds is None else grounds
    frames = {name: picture(name) for name in GAME_FRAMES}
    frames["black"] = flat(0)
    frames["tiny"] = scene(3)[:100, :120]
    crops = {name: picture(name) for name in NOT_PANELS}
    crops.update({f"meso/{name}": picture(name, MESO) for name in MESO_PICTURES})
    for name, crop in crops.items():
        for ground_name, ground in grounds.items():
            frames[f"{name}/{ground_name}"] = paste(ground, crop, (500, 200))
    return frames


def detection_frames(grounds: dict[str, np.ndarray] | None = None) -> dict[str, np.ndarray]:
    """All the frames the panel comparison runs on."""
    return {**panel_frames(grounds), **not_panel_frames(grounds)}


def spots(found: tuple[int, int] | None) -> list[tuple[int, int]]:
    """Places a panel is scored at: around the found one, and fixed ones (inside, at the edges, off the frame)."""
    fixed = [(403, 310), (4, 4), (6, 46), (1122, 544), (1123, 545), (-30, 10)]
    if found is None:
        return fixed
    x, y = found
    return [found, (x + 1, y + 1), (x - 2, y + 2), (x + 3, y), (x + 100, y), (x, y - 23), *fixed]


def panel_differences(name: str, frame: np.ndarray, legacy, detection) -> list[str]:
    """What differs between the frozen legacy panel code and ``detection`` (``src.detection.lie_detector``) on FRAME."""
    problems = []
    old = legacy.find_panel(frame)
    new = detection.find_panel(frame)
    if old != new or type(old) is not type(new) or type(old[0]) is not type(new[0]):
        problems.append(f"{name}: find_panel {old!r} / {new!r}")
    for at in spots(old[1]):
        pairs = {
            "layout_score": (legacy.layout_score(frame, at), detection.layout_score(frame, at)),
            "strip_score": (legacy.strip_score(frame, at), detection.strip_score(frame, at)),
            "strip_box": (legacy.strip_box(at), detection.strip_box(at)),
            "input_point": (legacy.input_point(at), detection.input_point(at)),
        }
        for what, (was, now) in pairs.items():
            if was != now or type(was) is not type(now):
                problems.append(f"{name}: {what} at {at} {was!r} / {now!r}")
    return problems


def detector_differences(name: str, frames: list[np.ndarray], legacy, detection) -> list[str]:
    """The confirming detector fed the same frames: the same answers, scores and places after each one."""
    problems = []
    for kwargs in ({}, {"confirm": 1}, {"threshold": legacy.MATCH_THRESHOLD}, {"threshold": 0.0, "confirm": 3}):
        old, new = legacy.CaptchaDetector(**kwargs), detection.CaptchaDetector(**kwargs)
        for number, frame in enumerate(frames):
            was = (old.update(frame), old.last_score, old.last_loc, old.present(frame), old.present(frame, old.last_loc or (0, 0)))
            now = (new.update(frame), new.last_score, new.last_loc, new.present(frame), new.present(frame, new.last_loc or (0, 0)))
            if was != now:
                problems.append(f"{name} {kwargs} frame {number}: {was} / {now}")
    return problems


# --- the pass notice ------------------------------------------------------------------------------


def notice_frames(grounds: dict[str, np.ndarray] | None = None, ok_sprite: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """Each recorded notice at a few places on each background, and the hard cases of the legacy tests.

    ``ok_sprite``: a game OK sprite (BGRA) to put a second dialog's button under the notice.
    """
    if grounds is None:
        grounds = {name: ground for name, ground in backgrounds().items() if name in ("scene", "game")}
    frames = {}
    for name, at in NOTICES.items():
        crop = picture(name)
        for shift in NOTICE_SHIFTS:
            for ground_name, ground in grounds.items():
                frames[f"{name}+{shift}/{ground_name}"] = paste(ground, crop, (at[0] + shift[0], at[1] + shift[1]))
    real = picture("passed_notice_real.png")
    blanked = real.copy()
    blanked[20:75, :] = blanked[20:21, :]  # the same popup and OK, the message rows the header's colour
    frames["text_blanked"] = paste(scene(0), blanked, NOTICES["passed_notice_real.png"])
    frames["half_off_the_left"] = paste(scene(0), real, (-200, 290))
    frames["room_of_truth"] = paste(flat(0), picture("room_of_truth.jpg"), (380, 80))
    frames["scene"] = scene(1)
    if ok_sprite is not None:
        other = paste(scene(0), real, NOTICES["passed_notice_real.png"])
        bgr = ok_sprite[..., :3]
        frames["another_dialogs_ok_below"] = paste(other, bgr, (595, 452))
    return frames


def covered_notice_frames() -> dict[str, np.ndarray]:
    """The real notice with something opaque and cursor-sized at each place on and around its OK button."""
    base = paste(scene(0), picture("passed_notice_real.png"), NOTICES["passed_notice_real.png"])
    frames = {}
    for dx in range(-20, 90, 30):
        for dy in range(-20, 30, 24):
            frame = base.copy()
            frame[414 + dy : 414 + dy + 32, 642 + dx : 642 + dx + 32] = 255
            frames[f"covered{dx:+d}{dy:+d}"] = frame
    return frames


def notice_differences(name: str, frame: np.ndarray, legacy, controller, *, regions=REGIONS) -> list[str]:
    """What differs between the frozen legacy notice code and ``controller`` (``src.game.lie_detector``) on FRAME."""
    notice = controller.PASS_NOTICE
    problems = []
    found = None
    for region in regions:
        old = legacy._find_pass_notice(frame, region)
        pairs = {
            "_find_pass_notice": (old, controller._find_pass_notice(frame, region)),
            "find_pass_notice": (legacy.find_pass_notice(frame, region), controller.find_pass_notice(frame, region)),
            "_find_passed_text": (legacy._find_passed_text(frame, region), notice.passed_text_at(frame, region)),
            "_find_ok_sprite": (legacy._find_ok_sprite(frame, region), _ok(notice.ok_button_at(frame, region))),
        }
        for what, (was, now) in pairs.items():
            if was != now:
                problems.append(f"{name}: {what} in {region} {was!r} / {now!r}")
        if region is None:
            found = old
    centres = [OK_CENTRE, (OK_CENTRE[0] + 3, OK_CENTRE[1] - 2), (OK_CENTRE[0], OK_CENTRE[1] + 150), (5, 5)]
    if found is not None:
        centres.append(found)
    for centre in centres:
        was, now = legacy.pass_notice_at(frame, centre), controller.pass_notice_at(frame, centre)
        if was != now or type(was) is not type(now):
            problems.append(f"{name}: pass_notice_at {centre} {was!r} / {now!r}")
        above_old = legacy._passed_text_above(frame, centre[0] - 41, centre[1] - 13)
        above_new = notice.passed_text_above(frame, (centre[0] - 41, centre[1] - 13))
        if above_old != above_new:
            problems.append(f"{name}: _passed_text_above {centre} {above_old!r} / {above_new!r}")
    return problems


def _ok(button):
    """``PassNotice.ok_button_at``'s answer in legacy's shape: ((x, y), (w, h)) or None."""
    if button is None:
        return None
    return tuple(button.at), tuple(button.size)


# --- the answer to type and the keys ----------------------------------------------------------------

READINGS = (
    ("FurvPu", "FurPu"),
    ("FurvPu", ""),
    ("lmpe", "Impe"),
    ("Dave7Ir", "Dave&Ir"),
    ("Fiance", "Fiancée"),
    ("ab", "ab"),
    ("", ""),
    ("PacPin", "PacPin"),
    ("MrDu", "Mr.Du"),
    ("Xy", "X\u2019y"),
)
SETTINGS = (True, False, None, 0, 1, "", "false", "no", [], ["x"])
MISSING = object()


def characters() -> list[str]:
    """Every character a name could hold and some it could not."""
    chars = [chr(code) for code in range(0x20, 0x250)]
    return [*chars, "\u2019", "\u00e9", "\u0663", "\uff21", "", "ab", "\n", "\t"]


def key_differences(legacy, controller) -> list[str]:
    """``_key_of`` on every character: the same key and Shift."""
    return [f"_key_of({ch!r}) {legacy._key_of(ch)!r} / {controller._key_of(ch)!r}"
            for ch in characters() if legacy._key_of(ch) != controller._key_of(ch)]


def answer_differences(legacy, controller, reading_type, local_settings) -> list[str]:
    """``_answer_to_type`` for each reading with each value of the setting (and with none)."""
    problems = []
    for value in (*SETTINGS, MISSING):
        def get(key, default=None, value=value):
            if key == controller.SETTING_NAME_LIST and value is not MISSING:
                return value
            return default
        with _attribute(local_settings, "get", get):
            for vote, listed in READINGS:
                reading = reading_type(vote, 1.0, (vote,) * 3, listed)
                was, now = legacy._answer_to_type(reading), controller._answer_to_type(reading)
                if was != now:
                    problems.append(f"setting {value!r}, reading {vote!r}/{listed!r}: {was!r} / {now!r}")
    return problems


# --- the simulated game ------------------------------------------------------------------------------

FPS = 10  # captured frames a second (the game gives 30; fewer keep a solve's checks quick, the same decisions taken)
START_S = 1000.0  # perf_counter at the start of a run
WALL_START_S = 1_766_000_000.0  # time.time at the start of a run
STAMP = "20261220_120000"  # time.strftime in a run: both sides record to the same folder name
COUNTDOWN_S = 60.0
NEXT_PANEL_S = 0.3  # a wrong answer: the next panel shows this long after Enter
NOTICE_AFTER_S = 0.4  # a right answer: the pass notice shows this long after Enter
READ_COST_S = 0.4  # a scripted reading takes this much simulated time, as the networks take real time
WINDOW = {"left": 100, "top": 50, "width": CLIENT_W, "height": CLIENT_H}
NOTICE_AT = NOTICES["passed_notice_real.png"]
OK_HALF = (41, 13)  # half the OK button: a click this close to its centre presses it
INPUT_ROWS = 30  # the answer box: the rows under the strip a click focuses it in
CURSOR = (12, 19)  # the hand cursor the game draws, white
SEED = 5
SHIFTED = {"1": "!", "5": "%", "7": "&", "8": "*", "9": "(", "0": ")", "-": "_", "=": "+", ";": ":", ",": "<",
           ".": ">", "/": "?", "'": '"'}


@dataclass(frozen=True)
class Captcha:
    """One captcha of a scenario: where its panel shows, which picture, the answer the game takes, its strip run."""

    at: tuple[int, int]  # the classic box's top-left in the client
    crop: str
    label: str
    strips: str | None = None  # a recorded strip run shown in the strip (the real reader reads it)


@dataclass(frozen=True)
class Scenario:
    """A Lie Detector as the simulated game plays it.

    ``readings``: what a scripted reader reads, (vote, listed) per reading in turn, the last one
    repeated; None: the real reader reads the strips. ``covered``: times the panel is hidden
    (mobs or effects over it). ``vanish_at``: the panel goes for good. ``vanish_on_read``: the
    panel goes for good as that reading (from 1) is made. ``moves``: the panel jumps to a place
    at a time. ``stall``: no new frames from the capture between two times. ``solved_at``: a
    human answers right at that time (``human`` scenarios watch with ``record_until_gone``).
    """

    name: str
    captchas: tuple[Captcha, ...]
    readings: tuple[tuple[str, str], ...] | None = (("PacPin", "PacPin"),)
    covered: tuple[tuple[float, float], ...] = ()
    vanish_at: float | None = None
    vanish_on_read: int | None = None
    moves: tuple[tuple[float, tuple[int, int]], ...] = ()
    stall: tuple[float, float] | None = None
    name_list: object = True
    available: bool = True
    background: str = "scene"
    human: bool = False
    solved_at: float | None = None
    window: dict = field(default_factory=lambda: dict(WINDOW))
    fps: int = FPS
    outcome: object = "passed"  # what legacy gives: the scenario tests what it names
    events: frozenset[str] = frozenset()  # events legacy records in it, among others


def _captcha(at, label, crop="panel_58s.jpg", strips=None):
    return Captcha(at, crop, label, strips)


SCENARIOS = (
    Scenario("pass_first", (_captcha((403, 310), "PacPin"),), events=frozenset({"passed_answer"})),
    Scenario("wrong_then_pass", (_captcha((403, 310), "Papyru"), _captcha((1080, 40), "itmentB", "panel_tan.jpg")),
             readings=(("Papyra", "Papyra"), ("itmentB", "itmentB")), events=frozenset({"wrong", "passed_answer"})),
    Scenario("four_wrong", tuple(_captcha(at, "ingMark") for at in ((403, 310), (80, 500), (1080, 40), (372, 440))),
             readings=(("wrong", "wrong"),), fps=5, outcome="failed", events=frozenset({"wrong", "gone_no_notice"})),
    Scenario("false_alarm", (_captcha((403, 310), "PacPin"),), vanish_at=0.8, outcome="false_alarm",
             events=frozenset({"panel_moved_or_gone", "false_alarm"})),
    Scenario("dips", (_captcha((403, 310), "PacPin"),), covered=((2.0, 2.6), (4.4, 4.9)),
             events=frozenset({"panel_dip", "passed_answer"})),
    Scenario("moved_mid_reading", (_captcha((403, 310), "PacPin", "panel_green.jpg"),), moves=((3.0, (900, 400)),),
             events=frozenset({"panel_moved_or_gone", "panel", "passed_answer"})),
    Scenario("gone_before_typing", (_captcha((403, 310), "PacPin"),), vanish_on_read=1, outcome="failed",
             events=frozenset({"panel_gone_before_typing", "gave_up"})),
    Scenario("too_short_then_right", (_captcha((403, 310), "PacPin"),), readings=(("ab", "ab"), ("PacPin", "PacPin")),
             events=frozenset({"votes", "passed_answer"})),
    Scenario("never_long_enough", (_captcha((403, 310), "PacPin"),), readings=(("ab", ""),), outcome="failed",
             events=frozenset({"too_few_frames", "panel", "gave_up"})),
    Scenario("capture_stalls", (_captcha((403, 310), "PacPin"),), stall=(0.5, 40.0),
             events=frozenset({"too_few_frames", "panel", "passed_answer"})),
    Scenario("no_model", (_captcha((403, 310), "PacPin"),), available=False, outcome="failed",
             events=frozenset({"no_model"})),
    Scenario("names_off", (_captcha((403, 310), "FurPu"), _captcha((80, 500), "FurPu")),
             readings=(("FurvPu", "FurPu"),), name_list=False, fps=5, outcome="failed",
             events=frozenset({"wrong", "gone_no_notice", "gave_up"})),
    Scenario("names_unset_symbols", (_captcha((403, 310), "Dave&Ir"),), readings=(("Dave7Ir", "Dave&Ir"),),
             name_list=MISSING, events=frozenset({"passed_answer"})),
    Scenario("tall_panel_on_a_game_frame", (_captcha((372, 440), "PacPin", "panel_tall_cursor_2.png"),),
             background="game", events=frozenset({"passed_answer"})),
    Scenario("real_reader", (_captcha((403, 310), "PacPin", strips="real_PacPin_strips.npz"),
                             _captcha((80, 500), "Papyru", strips="real_Papyru_strips.npz")), readings=None,
             events=frozenset({"votes", "passed_answer"})),
    Scenario("human_passes", (_captcha((403, 310), "PacPin"),), human=True, solved_at=4.0,
             outcome=("human", [True]), events=frozenset({"passed_notice_closed", "human_done"})),
    Scenario("human_misses", (_captcha((403, 310), "PacPin"),), human=True, vanish_at=3.0,
             outcome=("human", []), events=frozenset({"human_done"})),
    Scenario("human_panel_moves", (_captcha((403, 310), "PacPin"),), human=True, moves=((1.5, (80, 500)),),
             solved_at=3.5, outcome=("human", [True]), events=frozenset({"passed_notice_closed"})),
)


class SimClock:
    """Simulated time: it moves only when someone sleeps."""

    def __init__(self):
        self.t = 0.0

    def sleep(self, seconds):
        self.t += max(0.0, seconds)

    def perf_counter(self):
        return START_S + self.t

    def time(self):
        return WALL_START_S + self.t

    def strftime(self, _fmt, *_args):
        return STAMP

    def namespace(self):
        """A stand-in for the ``time`` module."""
        return SimpleNamespace(sleep=self.sleep, perf_counter=self.perf_counter, time=self.time,
                               strftime=self.strftime)


class SimGame:
    """The game client and the input driver for one run: frames by simulated time, input changes what they show."""

    name = "sim"

    def __init__(self, scenario: Scenario):
        self.scenario = scenario
        self.clock = SimClock()
        self.window = dict(scenario.window)
        self.ground = backgrounds()[scenario.background]
        self.inputs: list[tuple[float, str, str]] = []
        self.submitted: list[str] = []
        self.notice_closed_at = None
        self.cursor = (0, 0)
        self._shift = False
        self._focus = False
        self._typed = ""
        self._captcha = 0
        self._shown_at = 0.0
        self._wrong = 0
        self._solved_at = scenario.solved_at
        self._gone_at = scenario.vanish_at
        self._reads = 0
        self._cache: tuple[int, np.ndarray] | None = None
        self._strips = {name: np.load(FIXTURES / name)["strips"] for name in
                        {c.strips for c in scenario.captchas if c.strips}}

    # -- what the capture gives ---------------------------------------------------------------

    @property
    def frame(self) -> np.ndarray:
        """The newest captured frame: the same object until the next one is captured."""
        fps = self.scenario.fps
        index = int(self.clock.t * fps)
        stall = self.scenario.stall
        if stall is not None and stall[0] * fps <= index < stall[1] * fps:
            index = int(stall[0] * fps)
        if self._cache is None or self._cache[0] != index:
            self._cache = (index, self._render(index))
        return self._cache[1]

    def panel_at(self, t: float) -> tuple[int, int] | None:
        """The classic box's top-left of the panel showing at T, or None."""
        if self._ended(t) or t < self._shown_at:
            return None
        if any(start <= t < end for start, end in self.scenario.covered):
            return None
        at = self.scenario.captchas[self._captcha].at
        for when, place in self.scenario.moves:
            if t >= when:
                at = place
        return at

    def notice_shows(self, t: float) -> bool:
        return self._solved_at is not None and t >= self._solved_at and self.notice_closed_at is None

    def _ended(self, t: float) -> bool:
        if self._solved_at is not None and t >= self._solved_at:
            return True
        if self._gone_at is not None and t >= self._gone_at:
            return True
        return t >= COUNTDOWN_S or self._wrong >= len(self.scenario.captchas)

    def _render(self, index: int) -> np.ndarray:
        t = index / self.scenario.fps
        frame = self.ground.copy()
        at = self.panel_at(t)
        if at is not None:
            captcha = self.scenario.captchas[self._captcha]
            dx, dy = PANELS[captcha.crop]
            frame = paste(frame, picture(captcha.crop), (at[0] - dx, at[1] - dy))
            if captcha.strips:
                strips = self._strips[captcha.strips]
                strip = cv2.resize(strips[index % len(strips)], (196, 44), interpolation=cv2.INTER_LINEAR)
                frame = paste(frame, strip, (at[0] + 25, at[1] + 132))
        if self.notice_shows(t):
            frame = paste(frame, picture("passed_notice_real.png"), NOTICE_AT)
        x, y = self.cursor[0] - self.window["left"], self.cursor[1] - self.window["top"]
        frame[max(0, y) : max(0, y + CURSOR[1]), max(0, x) : max(0, x + CURSOR[0])] = 255
        return frame

    # -- the input driver ---------------------------------------------------------------------

    def key_down(self, key):
        self.inputs.append((round(self.clock.t, 6), "key_down", key.name))
        if key.name == "shift":
            self._shift = True
            return
        if not self._focus:
            return
        if key.name == "backspace":
            self._typed = self._typed[:-1]
        elif key.name == "enter":
            self._submit()
        elif self._shift and key.name in SHIFTED:
            self._typed += SHIFTED[key.name]
        elif self._shift:
            self._typed += key.name.upper()
        else:
            self._typed += key.name

    def key_up(self, key):
        self.inputs.append((round(self.clock.t, 6), "key_up", key.name))
        if key.name == "shift":
            self._shift = False

    def move_to(self, x, y):
        self.inputs.append((round(self.clock.t, 6), "move_to", f"{x},{y}"))
        self.cursor = (x, y)

    def button_down(self, button):
        self.inputs.append((round(self.clock.t, 6), "button_down", button))
        x, y = self.cursor[0] - self.window["left"], self.cursor[1] - self.window["top"]
        t = self.clock.t
        if self.notice_shows(t) and abs(x - OK_CENTRE[0]) <= OK_HALF[0] and abs(y - OK_CENTRE[1]) <= OK_HALF[1]:
            self.notice_closed_at = t
            return
        at = self.panel_at(t)
        if at is not None:
            sx, sy = at[0] + 25, at[1] + 132
            self._focus = sx <= x < sx + 196 and sy + 44 <= y < sy + 44 + INPUT_ROWS

    def button_up(self, button):
        self.inputs.append((round(self.clock.t, 6), "button_up", button))

    def cursor_position(self):
        return self.cursor

    def _submit(self):
        t = self.clock.t
        self.submitted.append(self._typed)
        label = self.scenario.captchas[self._captcha].label
        if self._typed.lower() == label.lower():
            self._solved_at = t + NOTICE_AFTER_S
        else:
            self._wrong += 1
            if self._wrong < len(self.scenario.captchas):
                self._captcha += 1
                self._shown_at = t + NEXT_PANEL_S
        self._typed = ""
        self._focus = False

    # -- the reader ---------------------------------------------------------------------------

    def read_made(self):
        """A reading is being made: it takes simulated time, and a scenario may end the panel now."""
        self._reads += 1
        if self.scenario.vanish_on_read == self._reads:
            self._gone_at = self.clock.t
        self.clock.sleep(READ_COST_S)

    def capture(self):
        """A stand-in for ``config.capture``: the newest frame and the client's place on the screen."""
        game = self

        class _Capture:
            window = self.window

            @property
            def frame(self):
                return game.frame

        return _Capture()

    def setting(self, key, default=None):
        """``local_settings.get`` in a run."""
        if key == "lie_detector.name_list" and self.scenario.name_list is not MISSING:
            return self.scenario.name_list
        return default

    def state(self) -> dict:
        """What the game saw, for the comparison."""
        return {"submitted": self.submitted, "wrong": self._wrong, "solved_at": self._solved_at,
                "notice_closed_at": self.notice_closed_at, "t": round(self.clock.t, 6)}


class ScriptedReader:
    """Reads what the scenario says, in turn; each reading takes simulated time."""

    def __init__(self, game: SimGame, reading_type, *, available=True):
        self._game = game
        self._reading_type = reading_type
        self._readings = game.scenario.readings
        self.available = available
        self.sizes: list[int] = []

    def read(self, strips):
        self.sizes.append(len(strips))
        index = min(len(self.sizes), len(self._readings)) - 1
        self._game.read_made()
        vote, listed = self._readings[index]
        return self._reading_type(vote, 2 / 3, (vote, listed or vote, vote), listed)


class RealReader:
    """The bot's reader, with the simulated time a reading takes."""

    def __init__(self, game: SimGame, reader):
        self._game = game
        self._reader = reader
        self.available = reader.available

    def read(self, strips):
        self._game.read_made()
        return self._reader.read(strips)


@dataclass
class SideRun:
    """Everything one side did in one scenario."""

    outcome: object
    printed: str
    recordings: list
    inputs: list
    game: dict
    reads: list


@contextlib.contextmanager
def _attribute(obj, name, value) -> Iterator[None]:
    """Set ``obj.name`` for the block; put back what was there (or nothing) after."""
    own = vars(obj) if hasattr(obj, "__dict__") else {}
    had = name in own
    old = own.get(name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        if had:
            setattr(obj, name, old)
        else:
            delattr(obj, name)


@contextlib.contextmanager
def package_logs_dropped() -> Iterator[None]:
    """maple_solver's own log events are dropped in the block: what is printed is then only what legacy printed.

    (The captcha reader logs each reading with its time in ms, which differs from run to run.)
    """
    import structlog

    def drop(*_args):
        raise structlog.DropEvent

    saved = structlog.get_config()
    structlog.configure(processors=[drop], cache_logger_on_first_use=False)
    try:
        yield
    finally:
        structlog.configure(**saved)


@contextlib.contextmanager
def _folder(path: Path) -> Iterator[None]:
    path.mkdir(parents=True, exist_ok=True)
    before = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(before)


def first_panel(scenario: Scenario, find_panel: Callable) -> tuple[np.ndarray, tuple[int, int]]:
    """The first frame of a scenario and the panel's top-left found in it (what the Notifier hands the solver)."""
    game = SimGame(scenario)
    frame = game.frame.copy()
    score, at = find_panel(frame)
    assert at is not None and score >= 0.82, (scenario.name, score, at)
    return frame, at


def run_side(controller, scenario: Scenario, first: tuple[np.ndarray, tuple[int, int]], workdir: Path,
             *, real_reader=None) -> SideRun:
    """One solve (or one human's answer) of ``scenario`` by ``controller`` (a module with ``LieDetectorSolver``)."""
    from src.common import config, vkeys
    from src.common.local_settings import local_settings
    from src.detection.captcha_solver import Reading

    game = SimGame(scenario)
    if scenario.readings is None:
        reader = RealReader(game, real_reader)
    else:
        reader = ScriptedReader(game, Reading, available=scenario.available)
    printed = io.StringIO()
    passed = []
    with contextlib.ExitStack() as stack:
        stack.enter_context(_attribute(controller, "time", game.clock.namespace()))
        stack.enter_context(_attribute(vkeys, "time", game.clock.namespace()))
        stack.enter_context(_attribute(vkeys, "random", random.Random(SEED).random))
        stack.enter_context(_attribute(vkeys, "_input", None))
        stack.enter_context(_attribute(config, "cursor_owner", None))
        stack.enter_context(_attribute(config, "capture", game.capture()))
        stack.enter_context(_attribute(local_settings, "get", game.setting))
        stack.enter_context(_folder(workdir))
        stack.enter_context(package_logs_dropped())
        stack.enter_context(contextlib.redirect_stdout(printed))
        vkeys.use_backend(game)
        solver = controller.LieDetectorSolver(reader=reader)
        if scenario.human:
            solver._record_human(first[1], lambda: passed.append(True))
            outcome = ("human", passed)
        else:
            outcome = solver.solve(first[0], first[1])
    return SideRun(outcome, printed.getvalue(), _recordings(workdir), game.inputs, game.state(),
                   getattr(reader, "sizes", []))


def _recordings(workdir: Path) -> list:
    """Each recording folder under WORKDIR: its events, strips and screenshots (by hash)."""
    found = []
    for folder in sorted((workdir / "logs" / "captcha").glob("*")):
        record = {"folder": folder.name}
        session = folder / "session.json"
        record["session"] = json.loads(session.read_text(encoding="utf-8")) if session.exists() else None
        strips = folder / "strips.npz"
        if strips.exists():
            data = np.load(strips)
            record["strips"] = (data["strips"].shape, hashlib.sha256(data["strips"].tobytes()).hexdigest(),
                                data["attempt"].tolist())
        record["shots"] = [(path.name, hashlib.sha256(path.read_bytes()).hexdigest())
                           for path in sorted(folder.glob("full_*.png"))]
        found.append(record)
    return found


def scenario_misses(scenario: Scenario, run: SideRun) -> list[str]:
    """Where a run did not end as its scenario is meant to (its outcome, and the events it must record)."""
    problems = []
    if run.outcome != scenario.outcome:
        problems.append(f"{scenario.name}: outcome {run.outcome!r}, meant {scenario.outcome!r}")
    kinds = {event["event"] for recording in run.recordings for event in (recording["session"] or [])}
    if not scenario.events <= kinds:
        problems.append(f"{scenario.name}: no {sorted(scenario.events - kinds)} among {sorted(kinds)}")
    return problems


def flow_differences(name: str, old: SideRun, new: SideRun) -> list[str]:
    """What differs between the two sides' runs of one scenario."""
    problems = []
    for what in ("outcome", "printed", "recordings", "inputs", "game", "reads"):
        was, now = getattr(old, what), getattr(new, what)
        if was != now:
            problems.append(f"{name}: {what} differ: {_first_difference(was, now)}")
    return problems


def _first_difference(was, now) -> str:
    if isinstance(was, list) and isinstance(now, list):
        for index, (a, b) in enumerate(zip(was, now, strict=False)):
            if a != b:
                return f"item {index}: {a!r} / {b!r}"
        return f"lengths {len(was)} / {len(now)}"
    return f"{str(was)[:2000]!r} / {str(now)[:2000]!r}"
