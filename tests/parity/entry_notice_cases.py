"""The recorded pictures, the sequences and the comparisons the entry notice parity tests and the live check share.

No pytest here: ``tests/live/solver/entry_notice_check.py`` runs on a VM with plain Python.

The real data are the entry notice pictures in ``tests/fixtures/lie_detector`` (``starburst_*``:
eleven recorded notices upright, turned, faint and on rainbow stripes, the notice lost over
monsters and scenery, and what scores like it: skill effects, the jail, the game menu, boss
banners, the COMBO counter), four other Lie Detector pictures, and the lossless crops of the
2026-12-13 notice's first second (``starburst_dim_sequence``) put back where they were on three
backgrounds. A few made pictures add the edges: a grey frame, one smaller than the template, a
flat one, the notice cut off at the frame's edge.

Each comparison returns a list of differences, empty when legacy and new agree in every number
(floats to the bit, and of the same type):

* ``still_differences``: one picture: the stroke and edge pictures, the frame turned back at
  every tilt, the score, the best match at every tilt and fine tilt, its text lines, the bars,
  the best over tilts, the click crop, the text cut-out, its features and the text score;
* ``detector_differences``: a detector over a sequence of frames on a clock: what every update
  returns, and the detector's whole state after it (sightings, streak, the tilt round, the
  pinned tilt, the dim track);
* ``tracker_differences``: a tracker over a sequence with clicks and jumps: every ``find`` and
  the tracker's whole state after it;
* ``scripted_*``: the detector and the tracker driven by scripted matches (as the legacy tests
  drive them), from the legacy tests' cases, the recorded round of 2026-12-13 and seeded random
  runs around every bar; the functions each side called, in order, are compared too.

A side is a pair of modules: the detector part and the text part. Legacy is the frozen copy
(both parts in one module); the new side is ``src.detection.starburst`` and
``src.detection.starburst_text``, the adapters over ``maple_solver.entry_notice``.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lie_detector"
DIM_SEQUENCE = FIXTURES / "starburst_dim_sequence"
LOST_ROUND = FIXTURES / "starburst_lost_20261213_notice.jsonl"
OTHER_PICTURES = ("room_of_truth.jpg", "figure_countdown_play.jpg", "figure_standby_window.png", "panel_58s.jpg")
SCREEN = (768, 1366)
DIM_BACKGROUNDS = (None, "starburst_neg_effects1.jpg", "starburst_neg_effects2.jpg")
PLAIN_LEVEL = 40
FRAME_S = 0.06  # time between two frames of a sequence (the notifier checks about 15 a second)
BLOCK = (168, 144)  # the text block's size: a scripted sighting's box


# --- what is compared ----------------------------------------------------------------------------


def plain(value) -> object:
    """``value`` as nested tuples that are equal exactly when the values are: floats to the bit, types included."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, np.ndarray):
        digest = hashlib.sha256(np.ascontiguousarray(value).tobytes()).hexdigest()
        return ("array", value.dtype.str, value.shape, digest)
    if isinstance(value, np.generic):
        return (type(value).__name__, plain(value.item()))
    if isinstance(value, float):
        return ("float", value.hex())
    if isinstance(value, int):
        return ("int", value)
    if isinstance(value, (tuple, list)):
        return (type(value).__name__, tuple(plain(item) for item in value))
    if hasattr(value, "score") and hasattr(value, "box"):
        return ("sighting", plain(value.score), plain(value.box), plain(value.centre), plain(value.angle))
    raise TypeError(f"no plain form for {type(value).__name__}")


def outcome(call: Callable[[], object]) -> object:
    """What a call gave, made plain: its value, or the type of what it raised."""
    try:
        return ("value", plain(call()))
    except Exception as error:  # noqa: BLE001 (raising is part of what legacy does)
        return ("raised", type(error).__name__)


@dataclass
class Side:
    """One side's modules: ``detection`` (the starburst part) and ``text`` (the text check)."""

    name: str
    detection: object
    text: object


def sides(legacy) -> tuple[Side, Side]:
    """(legacy, new): the frozen copy and today's adapters."""
    from src.detection import starburst, starburst_text

    return Side("legacy", legacy, legacy), Side("new", starburst, starburst_text)


def _compare(label: str, old: object, new: object, found: list[str]) -> None:
    if old != new:
        found.append(f"{label}: legacy {old} / new {new}")


# --- the pictures --------------------------------------------------------------------------------


def picture(name: str) -> np.ndarray:
    image = cv2.imread(str(FIXTURES / name))
    assert image is not None, name
    return image


def notice_pictures() -> list[str]:
    """Every recorded entry notice picture and look-alike: ``starburst_*`` pictures."""
    return sorted(path.name for path in FIXTURES.glob("starburst_*") if path.suffix in (".jpg", ".png"))


def dim_screens(behind: str | None) -> tuple[list[np.ndarray], list[float]]:
    """The 2026-12-13 notice's first second: its lossless crops put back where they were, on BEHIND; and their times."""
    index = json.loads((DIM_SEQUENCE / "index.json").read_text(encoding="utf-8"))
    plain_screen = np.full((*SCREEN, 3), PLAIN_LEVEL, np.uint8)
    background = plain_screen if behind is None else cv2.resize(picture(behind), (SCREEN[1], SCREEN[0]))
    screens, times = [], []
    for row in index:
        screen = background.copy()
        piece = cv2.imread(str(DIM_SEQUENCE / row["file"]))
        x, y = row["at"]
        screen[y : y + piece.shape[0], x : x + piece.shape[1]] = piece
        screens.append(screen)
        times.append(float(row["t"]))
    return screens, times


def made_pictures() -> dict[str, np.ndarray]:
    """Pictures that try the edges: grey, too small, flat, the notice cut off at each side of the frame."""
    green = picture("starburst_green.jpg")
    found = (732, 268)  # the green notice's centre
    made = {
        "grey": cv2.cvtColor(green, cv2.COLOR_BGR2GRAY),
        "too_small": green[:100, :150].copy(),
        "template_size": green[196 : 196 + 144, 648 : 648 + 168].copy(),
        "flat": np.full((400, 400, 3), 90, np.uint8),
        "black": np.zeros((*SCREEN, 3), np.uint8),
        "bgra": cv2.cvtColor(green, cv2.COLOR_BGR2BGRA),
    }
    for name, (dx, dy) in {"left": (-700, 0), "top": (0, -250), "right": (600, 0), "bottom": (0, 480)}.items():
        matrix = np.float32([[1, 0, dx], [0, 1, dy]])
        made[f"cut_{name}"] = cv2.warpAffine(green, matrix, (SCREEN[1], SCREEN[0]), borderMode=cv2.BORDER_CONSTANT)
    made["cut_corner"] = green[found[1] - 60 :, found[0] - 70 :].copy()
    return made


def still_pictures() -> dict[str, np.ndarray]:
    """Every picture the still comparisons run on, by name."""
    stills = {name: picture(name) for name in notice_pictures()}
    stills.update({name: picture(name) for name in OTHER_PICTURES})
    for behind in DIM_BACKGROUNDS:
        screens, _times = dim_screens(behind)
        for number in (0, len(screens) // 2, len(screens) - 1):
            stills[f"dim/{behind or 'plain'}/{number}"] = screens[number]
    stills.update({f"made/{name}": image for name, image in made_pictures().items()})
    return stills


# --- one picture ---------------------------------------------------------------------------------


def still_differences(name: str, frame: np.ndarray, legacy, *, text: bool = True,
                      tilts: tuple[float, ...] | None = None) -> list[str]:
    """Every result of one picture, both sides (see the module text).

    TILTS: only these tilts (and their fine neighbours) and no comparison of the whole pictures,
    for the live check, which has a second per frame; None: everything, every tilt.
    """
    old, new = sides(legacy)
    found: list[str] = []
    if tilts is None:
        _pictures(name, frame, old, new, found)
        _known_sightings(name, frame, old, new, found)
    _matches(name, frame, old, new, found, text=text, tilts=tilts)
    _compare(f"{name} text_score without a sighting", outcome(lambda: old.text.text_score(frame, None)),
             outcome(lambda: new.text.text_score(frame, None)), found)
    return found


KNOWN = ((648, 196, 168, 144), (732, 268))  # the green notice's box and centre (starburst_green.jpg)


def _known_sightings(name: str, frame: np.ndarray, old: Side, new: Side, found: list[str]) -> None:
    """The lines and the text at a sighting taken from the BGR notice picture, upright and turned, on FRAME.

    So a grey, BGRA or cut frame is measured at a place where a notice was, not only where its own
    best match lies.
    """
    box, centre = KNOWN
    for angle in (0.0, 12.0, -16.0):
        made = {side.name: side.detection.Starburst(score=0.6, box=box, centre=centre, angle=angle) for side in (old, new)}
        for key, check in (("lines_present", lambda side: side.detection.lines_present(frame, made[side.name])),
                           ("has_every_line", lambda side: side.detection.has_every_line(frame, made[side.name])),
                           ("text_score", lambda side: side.text.text_score(frame, made[side.name]))):
            _compare(f"{name} known sighting {angle} {key}", outcome(lambda check=check: check(old)),
                     outcome(lambda check=check: check(new)), found)


def _pictures(name: str, frame: np.ndarray, old: Side, new: Side, found: list[str]) -> None:
    """The stroke and edge pictures (at full and half size), and the frame turned back at a few tilts.

    Every call goes through ``outcome``: on a grey or BGRA frame raising on both sides is equal.
    """
    small = cv2.resize(frame, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    for label, image in (("full", frame), ("half", small)):
        for fn in ("stroke_map", "edge_map"):
            _compare(f"{name} {fn} {label}", outcome(lambda fn=fn, image=image: getattr(old.detection, fn)(image)),
                     outcome(lambda fn=fn, image=image: getattr(new.detection, fn)(image)), found)
    five = np.ones((5, 5), np.uint8)
    _compare(f"{name} stroke_map 5x5", outcome(lambda: old.detection.stroke_map(frame, five)),
             outcome(lambda: new.detection.stroke_map(frame, five)), found)
    for tilt in (-18, -7, 3, 12.0):
        _compare(f"{name} turned back {tilt}", outcome(lambda tilt=tilt: old.detection._turned_back(frame, tilt)),
                 outcome(lambda tilt=tilt: new.detection._turned_back(frame, tilt)), found)


def _matches(name: str, frame: np.ndarray, old: Side, new: Side, found: list[str], *, text: bool,
             tilts: tuple[float, ...] | None) -> None:
    """The score, every tilt's best match with its lines and bars, the best over tilts, the crop, the text."""
    _compare(f"{name} score_frame", outcome(lambda: old.detection.score_frame(frame)),
             outcome(lambda: new.detection.score_frame(frame)), found)
    for bar in (old.detection.MIN_SCORE, 0.3, 0.9):
        _compare(f"{name} find_starburst {bar}", outcome(lambda bar=bar: old.detection.find_starburst(frame, bar)),
                 outcome(lambda bar=bar: new.detection.find_starburst(frame, bar)), found)
    every = (0.0, *old.detection.TILTS)
    looked_at = every if tilts is None else tilts
    for tilt in looked_at:  # the fine tilts are looked at by best_of(tilts_near) below
        olds, news = _both(f"{name} best_match {tilt}", lambda side, tilt=tilt: side.detection.best_match(frame, tilt),
                           old, new, found)
        _sighting(f"{name} @ {tilt}", frame, olds, news, old, new, found, text=text and tilt in (0.0, 12, -18))
    for group in (looked_at, *(old.detection.tilts_near(t) for t in looked_at)):
        olds, news = _both(f"{name} best_of {group}", lambda side, group=group: side.detection.best_of(frame, group),
                           old, new, found)
        _sighting(f"{name} best of {group}", frame, olds, news, old, new, found, text=text and group is looked_at)


def _both(label: str, call, old: Side, new: Side, found: list[str]):
    """(legacy's value, new's value) of CALL(side), compared; None for a side that raised (the same, compared)."""
    values = {}
    outcomes = {}
    for side in (old, new):
        try:
            values[side.name] = call(side)
            outcomes[side.name] = ("value", plain(values[side.name]))
        except Exception as error:  # noqa: BLE001 (raising is part of what legacy does)
            values[side.name] = None
            outcomes[side.name] = ("raised", type(error).__name__)
    _compare(label, outcomes["legacy"], outcomes["new"], found)
    return values["legacy"], values["new"]


def _sighting(label: str, frame, olds, news, old: Side, new: Side, found: list[str], *, text: bool) -> None:
    """What both sides say of their own sightings (equal when the sightings were): lines, bars, crop, text."""
    checks = {
        "lines_present": lambda side, s: side.detection.lines_present(frame, s),
        "has_every_line": lambda side, s: side.detection.has_every_line(frame, s),
        "is_notice": lambda side, s: side.detection.is_notice(s),
        "still_notice": lambda side, s: side.detection.still_notice(s),
        "tilts_near": lambda side, s: side.detection.tilts_near(s.angle),
        "min_score": lambda side, s: side.detection.min_score(s.angle),
        "same_place": lambda side, s: side.detection.same_place(s, s),
        "same_place at the edge": lambda side, s: [
            side.detection.same_place(s, _moved(side, s, dx, dy))
            for dx, dy in _edge_steps(side.detection.SAME_PLACE_PX)
        ],
        "notice_crop": lambda side, s: side.detection.notice_crop(frame, s.box),
    }
    if olds is None or news is None:
        checks = {key: checks[key] for key in ("lines_present", "has_every_line", "is_notice", "still_notice")}
    for key, check in checks.items():
        _compare(f"{label} {key}", outcome(lambda: check(old, olds)), outcome(lambda: check(new, news)), found)
    if not text or olds is None or news is None:
        return
    scores = {side.name: outcome(lambda side=side, s=s: side.text.text_score(frame, s))
              for side, s in ((old, olds), (new, news))}
    _compare(f"{label} text_score", scores["legacy"], scores["new"], found)
    for side, s in ((old, olds), (new, news)):
        score = side.text.text_score(frame, s)
        scores[f"{side.name} other"] = outcome(lambda side=side, score=score: side.text.is_other_text(score))
    _compare(f"{label} is_other_text", scores["legacy other"], scores["new other"], found)
    if frame.ndim != 3:
        return
    for turn in old.text.TURNS:
        old_cut = outcome(lambda turn=turn: old.text.cutout(frame, olds, turn))
        _compare(f"{label} cutout {turn}", old_cut, outcome(lambda turn=turn: new.text.cutout(frame, news, turn)), found)
        cut = old.text.cutout(frame, olds, turn)
        _compare(f"{label} features {turn}", outcome(lambda cut=cut: old.text.features(cut)),
                 outcome(lambda cut=cut: new.text.features(cut)), found)


def _edge_steps(bar: int) -> tuple[tuple[int, int], ...]:
    """Moves to the edge of the same place and one past it, along each axis and both ways."""
    return tuple((dx, dy) for step in (bar, bar + 1) for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step)))


def _moved(side: Side, sighting, dx: int, dy: int):
    """SIGHTING (of SIDE's class) moved by (DX, DY)."""
    x, y, w, h = sighting.box
    return side.detection.Starburst(score=sighting.score, box=(x + dx, y + dy, w, h),
                                    centre=(sighting.centre[0] + dx, sighting.centre[1] + dy), angle=sighting.angle)


# --- sequences of real frames --------------------------------------------------------------------


class Clock:
    """A clock the sequence sets: what both sides' detectors read as now."""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def detector_state(detector) -> object:
    """Everything a detector holds, made plain; and which of its sightings are the same object."""
    pin = detector._pin
    pinned = None
    if pin is not None:
        pinned = (pin.tilt, pin.first, pin.hits, pin.checks, pin.confirmed, pin.misses)
    same = (detector.last is detector.best, detector.last is detector.best_tilted)
    held = [(at, sighting) for at, sighting in detector._dim]
    return plain((detector.last, detector.best, detector.best_tilted, detector.last_score, detector._streak,
                  detector._next_tilt, pinned, held, same))


def tracker_state(tracker) -> object:
    """Everything a tracker holds, made plain."""
    return plain((tracker.tilt, tracker._other, tracker._next, tracker._last, tracker._anchor, tracker._hold_min,
                  tracker._avoid, [(at, sighting) for at, sighting in tracker._track]))


def detector_differences(name: str, frames: list[np.ndarray], times: list[float], legacy) -> list[str]:
    """A fresh detector of each side over FRAMES at TIMES: every update's answer and the state after it."""
    old, new = sides(legacy)
    clocks = {side.name: Clock() for side in (old, new)}
    detectors = {side.name: side.detection.StarburstDetector(clock=clocks[side.name]) for side in (old, new)}
    found: list[str] = []
    for number, (frame, at) in enumerate(zip(frames, times, strict=True)):
        answers = {}
        for side in (old, new):
            clocks[side.name].t = at
            answers[side.name] = (outcome(lambda side=side: detectors[side.name].update(frame)),
                                  detector_state(detectors[side.name]))
        _compare(f"{name} update {number}", answers["legacy"], answers["new"], found)
        if found:
            return found  # the first difference: what follows it differs too
    return found


@dataclass
class TrackStep:
    """One step of a tracker sequence: a frame looked at (with NOW, or None), or a click or jump."""

    frame: np.ndarray | None = None
    now: float | None = None
    clicked: tuple[int, int] | None = None
    jumped: bool = False


def tracker_differences(name: str, tilt: float, seen_of, steps: list[TrackStep], legacy) -> list[str]:
    """A tracker of each side made at TILT with SEEN_OF(side) over STEPS: every answer and the state after it."""
    old, new = sides(legacy)
    seen = {side.name: seen_of(side) for side in (old, new)}
    found: list[str] = []
    _compare(f"{name} seen", plain(seen["legacy"]), plain(seen["new"]), found)
    trackers = {side.name: side.detection.NoticeTracker(tilt, seen[side.name]) for side in (old, new)}
    for number, step in enumerate(steps):
        answers = {}
        for side in (old, new):
            tracker = trackers[side.name]
            if step.clicked is not None:
                result = outcome(lambda tracker=tracker: tracker.clicked(step.clicked))
            elif step.jumped:
                result = outcome(tracker.jumped)
            else:
                result = outcome(lambda tracker=tracker: tracker.find(step.frame, step.now))
            answers[side.name] = (result, tracker_state(tracker))
        _compare(f"{name} step {number}", answers["legacy"], answers["new"], found)
        if found:
            return found
    return found


def still_runs(legacy) -> dict[str, list[np.ndarray]]:
    """Named runs of real frames for the detector: each still picture for three rounds of tilts, and mixes."""
    rounds = 3 * (len(legacy.TILTS) + legacy.PIN_CHECKS + 1)
    runs = {f"still/{name}": [picture(name)] * rounds for name in notice_pictures() + list(OTHER_PICTURES)}
    full = {name: picture(name) for name in ("starburst_green.jpg", "starburst_pink.jpg", "starburst_neg_effects1.jpg",
                                             "starburst_neg_game_menu.jpg", "starburst_round.jpg")}
    tilted = [picture(f"starburst_tilted_{n}.png") for n in (1, 2, 3)]
    rainbow = [picture(f"starburst_rainbow_{n}.png") for n in (1, 2, 3)]
    runs["mix/appears_and_goes"] = ([full["starburst_neg_effects1.jpg"]] * 4 + [full["starburst_green.jpg"]] * 6
                                    + [full["starburst_neg_effects1.jpg"]] * 6 + [full["starburst_pink.jpg"]] * 3)
    runs["mix/menu_then_notice"] = [full["starburst_neg_game_menu.jpg"]] * 5 + [full["starburst_round.jpg"]] * 5
    runs["mix/tilted_comes_and_goes"] = (tilted * (rounds // 3) + [picture("starburst_neg_boss_banner_1.png")] * 8
                                         + tilted * 4)
    runs["mix/rainbow_then_faint"] = rainbow * (rounds // 3) + [picture("starburst_turned_faint_1.png")] * rounds
    # frames that are not a BGR picture between notice frames: each update compared through outcome(), so an
    # exception on both sides counts as the same answer
    made = made_pictures()
    odd = [None, made["grey"], made["too_small"], made["bgra"]]
    runs["mix/odd_frames"] = [full["starburst_green.jpg"], *odd, full["starburst_pink.jpg"], *odd,
                              *[full["starburst_pink.jpg"]] * 3, *odd]
    return runs


def real_detector_runs(legacy) -> Iterator[tuple[str, list[np.ndarray], list[float]]]:
    """(name, frames, times) of every real-frame detector run: the still runs and the dim sequence on three grounds."""
    for name, frames in still_runs(legacy).items():
        yield name, frames, [number * FRAME_S for number in range(len(frames))]
    for behind in DIM_BACKGROUNDS:
        screens, times = dim_screens(behind)
        yield f"dim/{behind or 'plain'}", screens, times


def real_tracker_runs(legacy) -> Iterator[tuple[str, float, Callable, list[TrackStep]]]:
    """Trackers started from each recorded notice's confirmed sighting: held, clicked, the notice moved, jumped."""
    notices = ("starburst_green.jpg", "starburst_pink.jpg", "starburst_round.jpg", "starburst_tilted_1.png",
               "starburst_rainbow_2.png", "starburst_turned_faint_2.png", "starburst_lost_over_monsters.jpg")
    for name in notices:
        frame = picture(name)
        seen = _confirmed(frame, legacy)
        tilt = 0.0 if seen is None else seen.angle
        moved = np.roll(frame, (37, -52), axis=(0, 1))
        other = cv2.flip(frame, 1)
        steps = [TrackStep(frame, number * FRAME_S) for number in range(4)]
        if seen is not None:
            steps.append(TrackStep(clicked=seen.centre))
        steps += [TrackStep(frame, (4 + number) * FRAME_S) for number in range(3)]
        steps += [TrackStep(moved, (7 + number) * FRAME_S) for number in range(14)]
        steps += [TrackStep(jumped=True)] + [TrackStep(other, (21 + number) * FRAME_S) for number in range(6)]
        steps += [TrackStep(frame, None), TrackStep(moved, None)]

        def seen_of(side, name=name):
            return _confirmed(picture(name), side.detection)

        yield f"tracker/{name}", tilt, seen_of, steps


def _confirmed(frame: np.ndarray, detection):
    """The sighting a fresh detector of DETECTION confirms on the still FRAME within a round (None if none)."""
    detector = detection.StarburstDetector(clock=Clock())
    for _ in range(len(detection.TILTS) + detection.PIN_CHECKS + 1):
        if detector.update(frame):
            return detector.last
    return None


# --- scripted matches ----------------------------------------------------------------------------


@dataclass
class Script:
    """What scripted matches answer, frame by frame; the driver sets ``frame`` before each step.

    ``upright[i]``: (x, y, score) of the upright match on frame i, or None for no place at all.
    ``tilted(i, tilt)``: the turned match's (x, y, score) on frame i, or None. ``lines(i)``: the
    share of every text line of any match on frame i.
    """

    upright: list[tuple[int, int, float] | None]
    tilted: Callable[[int, float], tuple[int, int, float] | None]
    lines: Callable[[int], float]
    frame: int = 0
    calls: list = field(default_factory=list)


@contextlib.contextmanager
def scripted(module, script: Script) -> Iterator[None]:
    """MODULE's score_frame, best_match and lines_present answer from SCRIPT for the block (both sides alike)."""
    make = module.Starburst
    width, height = BLOCK

    def score_frame(frame):
        script.calls.append(("score_frame",))
        place = script.upright[script.frame]
        if place is None:
            return 0.0, None
        x, y, score = place
        return score, (x - width // 2, y - height // 2)

    def best_match(frame, tilt=0.0):
        script.calls.append(("best_match", tilt))
        if not tilt:
            place = script.upright[script.frame]
            if place is None:
                return None
            x, y, score = place
            return make(score=score, box=(x - width // 2, y - height // 2, width, height), centre=(x, y))
        place = script.tilted(script.frame, tilt)
        if place is None:
            return None
        x, y, score = place
        return make(score=score, box=(x - width // 2, y - height // 2, width, height), centre=(x, y),
                    angle=float(tilt))

    def lines_present(frame, found):
        script.calls.append(("lines_present", plain(found)))  # the whole sighting: centre, angle, score, box
        return script.lines(script.frame)

    saved = {name: getattr(module, name) for name in ("score_frame", "best_match", "lines_present")}
    module.score_frame, module.best_match, module.lines_present = score_frame, best_match, lines_present
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(module, name, value)


@dataclass
class ScriptedRun:
    """A scripted detector or tracker run: the script's parts, the times, and the tracker's events."""

    name: str
    upright: list
    tilted: Callable[[int, float], tuple[int, int, float] | None]
    lines: Callable[[int], float]
    times: list[float | None]
    tilt: float = 0.0
    seen: tuple[int, int, float] | None = None
    clicks: dict[int, tuple[int, int]] = field(default_factory=dict)  # before frame i: a click at this spot
    jumps: frozenset[int] = frozenset()  # before frame i: the notice jumped
    resets: frozenset[int] = frozenset()  # before frame i: the detector is reset (a detector run only)


def _script(run: ScriptedRun) -> Script:
    """A fresh script of RUN for one side: a scripted answer that changes per call starts over."""
    tilted = run.tilted.fresh() if isinstance(run.tilted, TiltScores) else run.tilted
    return Script(list(run.upright), tilted, run.lines)


def scripted_detector_differences(run: ScriptedRun, legacy) -> list[str]:
    """A detector of each side over RUN's scripted frames: answers, states and the functions called."""
    old, new = sides(legacy)
    found: list[str] = []
    seen = {}
    for side in (old, new):
        script, clock = _script(run), Clock()
        detector = side.detection.StarburstDetector(clock=clock)
        answers = []
        with scripted(side.detection, script):
            for number, at in enumerate(run.times):
                script.frame, clock.t = number, at
                if number in run.resets:  # the state before and after, both compared
                    before = detector_state(detector)
                    answers.append((outcome(detector.reset), before, detector_state(detector)))
                answers.append((outcome(lambda detector=detector: detector.update(None)), detector_state(detector)))
        seen[side.name] = (answers, plain(script.calls))
    for number, (old_answer, new_answer) in enumerate(zip(seen["legacy"][0], seen["new"][0], strict=True)):
        _compare(f"{run.name} step {number}", old_answer, new_answer, found)
        if found:
            return found
    _compare(f"{run.name} calls", seen["legacy"][1], seen["new"][1], found)
    return found


def scripted_tracker_differences(run: ScriptedRun, legacy) -> list[str]:
    """A tracker of each side over RUN's scripted frames, clicks and jumps: answers, states and calls."""
    old, new = sides(legacy)
    found: list[str] = []
    seen = {}
    width, height = BLOCK
    for side in (old, new):
        script = _script(run)
        start = None
        if run.seen is not None:
            x, y, score = run.seen
            start = side.detection.Starburst(score=score, box=(x - width // 2, y - height // 2, width, height),
                                             centre=(x, y), angle=float(run.tilt))
        tracker = side.detection.NoticeTracker(tilt=run.tilt, seen=start)
        answers = []
        with scripted(side.detection, script):
            for number, now in enumerate(run.times):
                script.frame = number
                if number in run.clicks:
                    tracker.clicked(run.clicks[number])
                if number in run.jumps:
                    tracker.jumped()
                answers.append((outcome(lambda tracker=tracker, now=now: tracker.find(None, now)),
                                tracker_state(tracker)))
        seen[side.name] = (answers, plain(script.calls))
    for number, (old_answer, new_answer) in enumerate(zip(seen["legacy"][0], seen["new"][0], strict=True)):
        _compare(f"{run.name} find {number}", old_answer, new_answer, found)
        if found:
            return found
    _compare(f"{run.name} calls", seen["legacy"][1], seen["new"][1], found)
    return found


def _nothing_tilted(_frame: int, _tilt: float) -> tuple[int, int, float] | None:
    return (84, 72, 0.2)


def _every_line(_frame: int) -> float:
    return 1.0


def _lines(share: float) -> Callable[[int], float]:
    return lambda _frame: share


class TiltScores:
    """The legacy tests' scripted tilts: the scores at a tilt in turn per call, the last one repeating.

    It changes as it is called: each side gets its own (``fresh``).
    """

    def __init__(self, by_tilt: dict[float, list[float]], place: tuple[int, int] = (400, 300)) -> None:
        self.by_tilt = by_tilt
        self.place = place
        self.queues = {tilt: list(scores) for tilt, scores in by_tilt.items()}

    def fresh(self) -> TiltScores:
        return TiltScores(self.by_tilt, self.place)

    def __call__(self, _frame: int, tilt: float) -> tuple[int, int, float]:
        scores = self.queues.get(tilt, [0.2])
        score = scores.pop(0) if len(scores) > 1 else scores[0]
        return (self.place[0], self.place[1], score)


def _tilt_scores(by_tilt: dict[float, list[float]]) -> TiltScores:
    return TiltScores(by_tilt)


def _wandering(x: int, y: int, score: float, frames: int = 30) -> list[tuple[int, int, float]]:
    return [(x + 2 * k, y + 2 * k, score) for k in range(frames)]


def _drifting(x: int, y: int, score: float, frames: int = 12) -> list[tuple[int, int, float]]:
    return [(x + 3 * k, y + 2 * k, score) for k in range(frames)]


def _times(count: int, every_s: float = FRAME_S) -> list[float | None]:
    return [k * every_s for k in range(count)]


def legacy_test_runs(legacy) -> list[ScriptedRun]:
    """The scripted cases of the legacy tests (tests/test_starburst.py), as runs of both sides."""
    tilts = legacy.TILTS
    runs = []
    for scores in ([0.56, 0.3], [0.51, 0.53, 0.53, 0.53], [0.51, 0.53, 0.56], [0.56, 0.56, 0.56, 0.6, 0.3],
                   [0.56, 0.56, 0.56, 0.50, 0.48]):
        for lines in (1.0, legacy.CONFIRM_LINES - 0.01, legacy.CONFIRM_LINES):
            runs.append(ScriptedRun(f"pinned {scores} lines {lines}", [(84, 72, 0.2)] * 12,
                                    _tilt_scores({tilts[0]: scores}), _lines(lines), _times(12)))
    for score in ((legacy.MIN_SCORE + legacy.CONFIDENT) / 2, legacy.CONFIDENT):
        for lines in (legacy.CONFIRM_LINES - 0.01, legacy.CONFIRM_LINES):
            runs.append(ScriptedRun(f"upright {score} lines {lines}", [(400, 300, score)] * 6,
                                    lambda _f, _t: None, _lines(lines), _times(6)))
    dim = [
        ("dim wandering", _wandering(330, 330, 0.52), 1.0),
        ("dim menu", [(500, 224, 0.52)] * 40, 1.0),
        ("dim banner", [(900 - 12 * k, 224 + (k % 2) * 2, 0.52) for k in range(40)], 1.0),
        ("dim line missing", _wandering(330, 330, 0.52, frames=40), legacy.DIM_LINES - 0.05),
        ("dim too weak", _wandering(330, 330, legacy.DIM_MIN - 0.02, frames=40), 1.0),
        ("dim here and there", [(200 + (k * 37) % 9 * 110, 150 + (k * 53) % 5 * 90, 0.52) for k in range(40)], 1.0),
        ("dim still then a step", [(500, 224, 0.50)] * 50 + [(500, 233, 0.50)] * 3, 1.0),
        ("dim panning", [(330 + 9 * k, 330 + 7 * k, 0.52) for k in range(40)], 1.0),
        ("dim floating up", [(500 + k % 3, 400 - 9 * k, 0.52) for k in range(40)], 1.0),
        ("dim stops wandering", _wandering(330, 330, 0.52, frames=25) + [(378, 378, 0.52)] * 40, 1.0),
        ("dim goes", _wandering(330, 330, 0.52, frames=25) + [(84, 72, 0.2)] * 3
         + _wandering(330, 330, 0.52, frames=10), 1.0),
    ]
    hidden = _wandering(330, 330, 0.52, frames=30)
    hidden[8], hidden[12] = (900, 120, 0.50), (354, 354, 0.30)
    dim.append(("dim one frame hidden", hidden, 1.0))
    for name, upright, lines in dim:
        runs.append(ScriptedRun(name, upright, _nothing_tilted, _lines(lines), _times(len(upright))))
    # reset() with something to forget: an upright streak, a pinned tilt (confirmed or not), a dim track
    runs += [
        ScriptedRun("reset with a streak", [(400, 300, legacy.MIN_SCORE)] * 4, lambda _f, _t: None, _every_line,
                    _times(4), resets=frozenset({1})),
        ScriptedRun("reset with a pin", [(84, 72, 0.2)] * 6, _tilt_scores({tilts[0]: [0.56, 0.53]}), _every_line,
                    _times(6), resets=frozenset({1})),
        ScriptedRun("reset with a confirmed pin", [(84, 72, 0.2)] * 8, _tilt_scores({tilts[0]: [0.56, 0.56, 0.56]}),
                    _every_line, _times(8), resets=frozenset({4})),
        ScriptedRun("reset mid-dim", _wandering(330, 330, 0.52, frames=40), _nothing_tilted, _every_line,
                    _times(40), resets=frozenset({10, 25})),
    ]
    return runs


def legacy_tracker_runs(legacy) -> list[ScriptedRun]:
    """The legacy tests' tracker cases, and the recorded round of 2026-12-13, as runs of both sides."""
    runs = [
        ScriptedRun("held near", [(410, 305, 0.52)], _nothing_tilted, _every_line, _times(1), seen=(400, 300, 0.8)),
        ScriptedRun("held too low", [(410, 305, legacy.HOLD_MIN - 0.01)], _nothing_tilted, _every_line, _times(1),
                    seen=(400, 300, 0.8)),
        ScriptedRun("held too far", [(400 + legacy.HOLD_PX + 5, 300, 0.52)], _nothing_tilted, _every_line,
                    _times(1), seen=(400, 300, 0.8)),
        ScriptedRun("never seen", [(410, 305, 0.52)], _nothing_tilted, _every_line, _times(1)),
        ScriptedRun("hold drifts", [(400 + 25 * k, 300, 0.50) for k in range(1, 5)], _nothing_tilted, _every_line,
                    _times(4), seen=(400, 300, 0.8)),
        ScriptedRun("chain wanders off", [(400 + 35 * k, 300, 0.50) for k in range(1, 8)], _nothing_tilted,
                    _every_line, _times(7), seen=(400, 300, 0.8)),
        ScriptedRun("sure moves anchor", [(430, 300, 0.50), (460, 300, 0.50), (490, 300, 0.80), (520, 300, 0.50),
                                          (550, 300, 0.50), (580, 300, 0.50)], _nothing_tilted, _every_line,
                    _times(6), seen=(400, 300, 0.8)),
        ScriptedRun("own tilt then another", [(400, 300, 0.8)] + [(400, 300, 0.2)] * 9,
                    _tilt_scores({12: [0.6]}), _every_line, _times(10)),
        ScriptedRun("another tilt once", [(400, 300, 0.2)] * 4, _tilt_scores({legacy.TILTS[0]: [0.6, 0.3]}),
                    _every_line, _times(4)),
        ScriptedRun("turned holds at 0.50", [(400, 300, 0.2)] * 3, _tilt_scores({12: [0.50]}), _every_line,
                    _times(3), tilt=12),
        ScriptedRun("turned lost at 0.48", [(400, 300, 0.2)] * 3, _tilt_scores({12: [0.48]}), _every_line,
                    _times(3), tilt=12),
        ScriptedRun("nothing found", [(400, 300, 0.2)] * 3, _nothing_tilted, _every_line, _times(3), tilt=12),
    ]
    jumped_after = {0: (300, 300)}
    for name, upright, lines in (
        ("followed after a click", _drifting(700, 200, 0.40), 1.0),
        ("drift without the lines", _drifting(700, 200, 0.40, frames=30), legacy.LINE_MIN - 0.05),
        ("ui text", [(700, 200, 0.43)] * 30, 1.0),
        ("scrolling", [(500 + 6 * k, 152, 0.45) for k in range(30)], 1.0),
        ("here and there", [(200 + (k * 37) % 9 * 110, 150 + (k * 53) % 5 * 90, 0.45) for k in range(30)], 1.0),
        ("stayed at the spot", _drifting(330, 320, 0.45, frames=8), 1.0),
        ("too weak", _drifting(700, 200, legacy.TRACK_MIN - 0.02, frames=30), 1.0),
    ):
        runs.append(ScriptedRun(name, upright, _nothing_tilted, _lines(lines), _times(len(upright)),
                                seen=(300, 300, 0.8), clicks=jumped_after, jumps=frozenset({0})))
    runs.append(ScriptedRun("no click: never followed", _drifting(700, 200, 0.40), _nothing_tilted, _every_line,
                            _times(12), seen=(300, 300, 0.8)))
    upright = _drifting(700, 200, 0.40, frames=40)

    def stray(frame: int, tilt: float):
        return (1000, 100, 0.6 if (frame, tilt) == (3, legacy.TILTS[3]) else 0.2)

    runs.append(ScriptedRun("stray hit while tracking", upright[:14], stray, _every_line, _times(14),
                            seen=(300, 300, 0.8), clicks=jumped_after, jumps=frozenset({0})))
    runs.append(_lost_round())
    return runs


def _lost_round() -> ScriptedRun:
    """The live scores and places of the 2026-12-13 round that ended in the jail, with its one click."""
    rows = [json.loads(line) for line in LOST_ROUND.read_text(encoding="utf-8").splitlines()]
    upright = []
    clicks = {}
    for number, row in enumerate(rows):
        x, y, w, h = row["box"]
        upright.append((x + w // 2, y + h // 2, row["score"]))
        if row["state"] == "click":
            clicks[number] = (row["box"][0] + 84, row["box"][1] + 72)
    # The clicker counted that click (and told the tracker the notice had jumped) once nothing near the
    # clicked spot had been seen for LEFT_SPOT_S (0.4 s): the last match there is row 23 (5.264 s), row 29
    # (5.713 s) is the first 0.4 s after it, so the jump is known from row 30 on.
    return ScriptedRun("lost round 2026-12-13", upright, _nothing_tilted, _lines(0.4), [row["t"] for row in rows],
                       seen=(322, 334, 0.585), clicks=clicks, jumps=frozenset({30}))


def random_runs(legacy, count: int, seed: int, frames: int = 60) -> list[ScriptedRun]:
    """COUNT seeded runs around every bar: a match that drifts, jumps, dims and hides; turned looks; clicks."""
    bars = (legacy.MIN_SCORE, legacy.CONFIDENT, legacy.TILTED_MIN, legacy.TILTED_SURE, legacy.TILTED_PIN,
            legacy.TILTED_HOLD, legacy.HOLD_MIN, legacy.DIM_MIN, legacy.TRACK_MIN)
    shares = (0.0, 0.1, legacy.LINE_MIN, 0.2, legacy.CONFIRM_LINES - 0.01, legacy.CONFIRM_LINES, 0.5, 1.0)
    runs = []
    for number in range(count):
        rng = random.Random(seed * 100_003 + number)  # noqa: S311 (a test's seeded run)
        upright, times = _random_path(rng, frames, bars), _random_times(rng, frames)
        line_of = [rng.choice(shares) for _ in range(frames)]
        salt = rng.randrange(1 << 30)
        quiet = [False] * frames  # frames on which no tilt scores much (a low drift after a jump)

        def tilted(frame: int, tilt: float, salt=salt, upright=upright, bars=bars, quiet=quiet):
            pick = random.Random(f"{salt}/{frame}/{tilt!r}")  # noqa: S311 (the same answer for the same question)
            place = upright[frame] or (683, 384, 0.0)
            if pick.random() < 0.05:  # noqa: PLR2004 (now and then: nothing at this tilt)
                return None
            if quiet[frame]:
                return (place[0] + pick.randint(-40, 40), place[1] + pick.randint(-40, 40), pick.random() * 0.3)
            score = pick.choice(bars) + pick.choice((-0.01, 0.0, 0.01)) if pick.random() < 0.4 else pick.random() * 0.5  # noqa: PLR2004
            return (place[0] + pick.randint(-40, 40), place[1] + pick.randint(-40, 40), score)

        clicks = {k: (upright[k] or (683, 384, 0))[:2] for k in range(frames) if rng.random() < 0.06}  # noqa: PLR2004
        jumps = frozenset(k for k in range(frames) if rng.random() < 0.05)  # noqa: PLR2004
        if rng.random() < 0.3:  # noqa: PLR2004 (a click, the jump, and a low match drifting where it went)
            at = rng.randrange(frames // 2)
            _low_drift(rng, upright, times, at, legacy)
            for k in range(at + 1, frames):
                quiet[k], line_of[k] = True, rng.choice((legacy.LINE_MIN, 0.4, 1.0, 1.0, 0.1))
            clicks[at] = (upright[at] or (683, 384, 0))[:2]
            jumps = jumps | {at + 1 + rng.randrange(3)}
        resets = frozenset(k for k in range(frames) if rng.random() < 0.03)  # noqa: PLR2004
        start = upright[0] if rng.random() < 0.7 else None  # noqa: PLR2004
        tilt = rng.choice((0.0, 0.0, *legacy.TILTS))
        if any(quiet):
            tilt = 0.0
        runs.append(ScriptedRun(f"random {seed}/{number}", upright, tilted, lambda f, line_of=line_of: line_of[f],
                                times, tilt=tilt, seen=start, clicks=clicks, jumps=jumps, resets=resets))
    return runs


def _low_drift(rng: random.Random, upright: list, times: list, at: int, legacy) -> None:
    """From frame AT + 1: a match under the hold's bar that wanders as the notice does, far from AT's place."""
    x, y = rng.randint(100, 1200), rng.randint(80, 680)
    if upright[at] is not None and abs(x - upright[at][0]) + abs(y - upright[at][1]) < 2 * legacy.TRACK_AVOID_PX:
        x = (x + 600) % 1300
    start = times[at] if times[at] is not None else 0.0
    for k in range(at + 1, len(upright)):
        x, y = x + rng.randint(-1, 4), y + rng.choice((-3, -2, 2, 3))
        upright[k] = (x, y, rng.uniform(legacy.TRACK_MIN - 0.01, legacy.HOLD_MIN))
        times[k] = round(start + (k - at) * rng.choice((0.05, 0.06, 0.07)), 3)


def _random_path(rng: random.Random, frames: int, bars: tuple[float, ...]) -> list[tuple[int, int, float] | None]:
    x, y = rng.randint(100, 1200), rng.randint(80, 680)
    path: list[tuple[int, int, float] | None] = []
    for _ in range(frames):
        roll = rng.random()
        if roll < 0.04:  # noqa: PLR2004 (no place at all)
            path.append(None)
            continue
        if roll < 0.12:  # noqa: PLR2004 (a jump)
            x, y = rng.randint(100, 1200), rng.randint(80, 680)
        else:
            x, y = x + rng.randint(-6, 6), y + rng.randint(-5, 5)
        near = rng.random() < 0.7  # noqa: PLR2004
        score = rng.choice(bars) + rng.choice((-0.011, -0.001, 0.0, 0.001, 0.02)) if near else rng.random()
        path.append((x, y, score))
    return path


def _random_times(rng: random.Random, frames: int) -> list[float | None]:
    times: list[float | None] = []
    t = rng.random()
    for _ in range(frames):
        t += rng.choice((0.03, 0.05, 0.06, 0.1, 0.2, 0.26, 0.6))
        times.append(None if rng.random() < 0.03 else round(t, 3))  # noqa: PLR2004 (a find without a time)
    return times


def detector_times(run: ScriptedRun) -> ScriptedRun:
    """RUN for a detector: every frame has a time (the detector's clock always reads one)."""
    times, last = [], 0.0
    for at in run.times:
        last = last if at is None else at
        times.append(last)
    return ScriptedRun(run.name, run.upright, run.tilted, run.lines, times, resets=run.resets)


# --- the text check's weights --------------------------------------------------------------------


def weights_outcomes(text, path: Path) -> tuple[object, str]:
    """(the weights read from PATH by TEXT's reader, made plain; what it printed)."""
    import io
    from contextlib import redirect_stdout

    saved = text.WEIGHTS_PATH
    text.WEIGHTS_PATH = str(path)
    printed = io.StringIO()
    try:
        with redirect_stdout(printed):
            result = outcome(text._read_weights)
    finally:
        text.WEIGHTS_PATH = saved
    return result, printed.getvalue()


def is_nan(value: float) -> bool:
    """True for a float that is not a number."""
    return isinstance(value, float) and math.isnan(value)


def decision_counts(detection, runs: list[ScriptedRun]) -> dict[str, int]:
    """How often RUNS take each of the detector's and the tracker's decisions, on DETECTION's side.

    Counted by watching the decisions themselves (the tracker's hold, track and jump; the detector's
    door and its state), so a run that never reaches one shows up as a zero.
    """
    counts = dict.fromkeys(("upright", "dim", "turned", "followed_turned", "hold_at_hold_min", "track_at_track_min",
                            "jumped_with_a_notice", "reset_streak", "reset_pin", "reset_dim"), 0)
    for run in runs:
        _count_detector(detection, detector_times(run), counts)
        _count_tracker(detection, run, counts)
    return counts


def _count_detector(detection, run: ScriptedRun, counts: dict[str, int]) -> None:
    script, clock = _script(run), Clock()
    detector = detection.StarburstDetector(clock=clock)
    with scripted(detection, script):
        for number, at in enumerate(run.times):
            script.frame, clock.t = number, at
            if number in run.resets:
                counts["reset_streak"] += int(detector._streak > 0)
                counts["reset_pin"] += int(detector._pin is not None)
                counts["reset_dim"] += int(bool(detector._dim))
                detector.reset()
            followed = detector._pin is not None and detector._pin.confirmed
            if not detector.update(None):
                continue
            last = detector.last
            if last.angle:
                counts["followed_turned" if followed else "turned"] += 1
            elif detector._dim and detector._dim[-1][1] is last:
                counts["dim"] += 1
            else:
                counts["upright"] += 1


def _count_tracker(detection, run: ScriptedRun, counts: dict[str, int]) -> None:
    script, (width, height) = _script(run), BLOCK
    start = None
    if run.seen is not None:
        x, y, score = run.seen
        start = detection.Starburst(score=score, box=(x - width // 2, y - height // 2, width, height),
                                    centre=(x, y), angle=float(run.tilt))
    tracker = detection.NoticeTracker(tilt=run.tilt, seen=start)
    held, follow = tracker._held, tracker._follow

    def watched_held(found):
        answer = held(found)
        counts["hold_at_hold_min"] += int(answer and tracker._hold_min == detection.HOLD_MIN)
        return answer

    def watched_follow(found, now, frame):
        answer = follow(found, now, frame)
        counts["track_at_track_min"] += int(answer is not None and answer.score < detection.HOLD_MIN)
        return answer

    tracker._held, tracker._follow = watched_held, watched_follow
    with scripted(detection, script):
        for number, now in enumerate(run.times):
            script.frame = number
            if number in run.clicks:
                tracker.clicked(run.clicks[number])
            if number in run.jumps:
                counts["jumped_with_a_notice"] += int(tracker._last is not None)
                tracker.jumped()
            tracker.find(None, now)
