"""The pictures, rounds and comparisons the figure tracker's parity tests and the live check share.

No pytest here: ``tests/live/solver/figure_check.py`` runs on a VM with plain Python.

The real data in the repository are the figure pictures of ``tests/fixtures/lie_detector`` (two
countdowns frame by frame, a countdown and a round's play area, the standby window, four cut-outs of
the banner's place) and the 50 play-area frames of ``assets/detection/figure/bench_clip.npz``. The
recorded rounds themselves are outside it (``recorded_rounds``), on the development PC only. Drawn
rounds (``SCRIPTS``) add what a tracker meets once in many rounds; ``Reached`` counts, on the legacy
side, how often each of those things happened.

Each comparison returns a list of differences, empty when legacy and new agree in every number
(floats and arrays to the bit, and of the same type), in what they raise and in every printed line:

* ``picture_differences``: one play-area picture: the grey field, the crosshair, the white blobs,
  the lock, the repaired masks, the edges, the standby test;
* ``shape_differences``: one lock-on mask: the template at every angle, its symmetry, its sample
  points, the cues and the own-motion evidence of many poses on given fields;
* ``part_differences``: the step clock, the cursor's filters, the background's fits and the second
  layer on made numbers;
* ``lock_differences``: a lock finder over a countdown, with its whole state after every frame;
* ``Match``: a tracker of each side over a round, frame by frame: the point, what the solver reads
  (``aim_state``, ``snapshot``, ``describe``, ``counters``, ...) and the whole state.

One OpenCV function does not repeat itself: the last digit of ``cv2.magnitude`` depends on where its
arrays sit in memory (IPP), so the path tracker's evidence differs in the last digit between two runs
of the *same* code (measured 2026-12-23: of 21 operations the trackers use, only this one). That digit
could decide a comparison and send two runs apart (it was never seen to). Both sides are therefore compared with their arrays put
at the same alignment (``steady_magnitude``); ``unsteady_distances`` measures what happens without it.

A side is the folder of the figure modules: legacy is the frozen copy, the new side is
``src.detection.figure``, the adapters over ``maple_solver.figure``.
"""

from __future__ import annotations

import collections
import contextlib
import hashlib
import importlib
import io
import json
import sys
import threading
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lie_detector"
BENCH_CLIP = ROOT / "assets" / "detection" / "figure" / "bench_clip.npz"
MODULES = ("background", "choice", "cues", "cursor", "lock", "motion", "own_motion", "paths", "pose_filter",
           "template", "tracker")
KINDS = ("filter", "paths")
W, H = 758, 508
WINDOW = (768, 599)
PLAY = np.s_[25:533, 5:763]  # of the window
RECENT = 8  # frames before a field the solver hands its tracker (RECENT_FRAMES)


# --- what is compared ----------------------------------------------------------------------------


def plain(value) -> object:
    """``value`` as nested tuples that are equal exactly when the values are: floats to the bit, types included."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, np.ndarray):
        digest = hashlib.blake2b(np.ascontiguousarray(value).data if value.size else b"", digest_size=16).hexdigest()
        return ("array", value.dtype.str, value.shape, digest)
    if isinstance(value, np.generic):
        return (type(value).__name__, plain(value.item()))
    if isinstance(value, float):
        return ("float", value.hex())
    if isinstance(value, int):
        return ("int", value)
    if isinstance(value, dict):
        return ("dict", tuple((plain(key), plain(item)) for key, item in value.items()))
    if isinstance(value, (tuple, list)):
        return (type(value).__name__, tuple(plain(item) for item in value))
    raise TypeError(f"no plain form for {type(value).__name__}")


class OwnLines(io.TextIOBase):
    """A stream that keeps what the thread that made it writes; what another thread writes goes on to ``through``.

    On a game VM the capture service logs a line a minute from its own thread. Taken for a call's own, such
    a line made two calls with equal results look different (the live check on Maple2, 2026-12-23).
    """

    def __init__(self, through: object) -> None:
        super().__init__()
        self._owner, self._through, self._kept = threading.get_ident(), through, io.StringIO()

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        if threading.get_ident() == self._owner:
            return self._kept.write(text)
        if self._through is not None:  # None: a program without a console
            self._through.write(text)
        return len(text)

    def flush(self) -> None:
        if self._through is not None:
            self._through.flush()

    def lines(self) -> tuple[str, ...]:
        """The lines the owning thread wrote."""
        return tuple(self._kept.getvalue().splitlines())


def outcome(call: Callable[[], object]) -> object:
    """What a call gave, made plain: ("value", it) or ("raised", (type, message)), then the lines the call
    itself put on stdout and stderr (another thread's lines are not the call's)."""
    said, complained = OwnLines(sys.stdout), OwnLines(sys.stderr)
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(complained):
        try:
            answer = ("value", plain(call()))
        except Exception as error:  # noqa: BLE001 (raising is part of what legacy does)
            answer = ("raised", (type(error).__name__, str(error)))
    return (*answer, said.lines(), complained.lines())


def gave_something(answer) -> bool:
    """True for an ``outcome`` that is a value and not None: a finder's lock, for one."""
    return answer[0] == "value" and answer[1] is not None


@dataclass
class Side:
    """One side's modules by name."""

    name: str
    modules: dict[str, object]

    def __getattr__(self, name):
        try:
            return self.__dict__["modules"][name]
        except KeyError:
            raise AttributeError(name) from None


def _side(name: str, package: str) -> Side:
    return Side(name, {module: importlib.import_module(f"{package}.{module}") for module in MODULES})


def sides() -> tuple[Side, Side]:
    """(legacy, new): the frozen copy and today's adapters."""
    return _side("legacy", "tests.parity.legacy_figure_reference"), _side("new", "src.detection.figure")


ALIGNMENT = 64


def _aligned(shape: tuple[int, ...]) -> np.ndarray:
    """An uninitialised float32 array that starts at a multiple of ``ALIGNMENT`` bytes."""
    size = int(np.prod(shape)) * 4
    raw = np.empty(size + ALIGNMENT, np.uint8)
    start = -raw.ctypes.data % ALIGNMENT
    return raw[start : start + size].view(np.float32).reshape(shape)


@contextlib.contextmanager
def steady_magnitude() -> Iterator[None]:
    """Inside the block ``cv2.magnitude`` gives the same digits for the same numbers, wherever they lie."""
    real = cv2.magnitude

    def steady(x, y):
        arrays = []
        for values in (x, y):
            arrays.append(_aligned(values.shape))
            arrays[-1][...] = values
        return real(*arrays, _aligned(x.shape))

    cv2.magnitude = steady
    try:
        yield
    finally:
        cv2.magnitude = real


def _short(value: object) -> str:
    text = str(value)
    return text if len(text) <= 300 else text[:300] + "..."


def _compare(label: str, old: object, new: object, found: list[str]) -> None:
    if old != new:
        found.append(f"{label}: legacy {_short(old)} / new {_short(new)}")


def _compare_named(label: str, old: dict, new: dict, found: list[str]) -> None:
    for name in old.keys() | new.keys():
        _compare(f"{label} {name}", old.get(name, "missing"), new.get(name, "missing"), found)


# --- pictures ------------------------------------------------------------------------------------


def picture(name: str) -> np.ndarray:
    """A fixture picture as OpenCV reads it."""
    image = cv2.imread(str(FIXTURES / name))
    if image is None:
        raise FileNotFoundError(name)
    return image


def countdowns() -> dict[str, list[tuple[np.ndarray, float]]]:
    """The two recorded countdowns: [(play area, t), ...]."""
    found = {}
    folder = FIXTURES / "figure_countdown_maple_2012"
    rows = json.loads((folder / "frames.json").read_text(encoding="utf-8"))["frames"]
    found["maple_2012"] = [(picture(f"{folder.name}/{row['file']}")[PLAY], row["t"]) for row in rows]
    folder = FIXTURES / "figure_countdown_under_digits_2112"
    meta = json.loads((folder / "frames.json").read_text(encoding="utf-8"))
    x, y = meta["at"]
    frames = []
    for row in meta["frames"]:
        crop = picture(f"{folder.name}/{row['file']}")
        play = np.full((H, W, 3), 120, np.uint8)
        play[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
        frames.append((play, row["t"]))
    found["under_digits_2112"] = frames
    return found


def with_crosshair(play: np.ndarray, at: tuple[float, float]) -> np.ndarray:
    """``play`` with the game's green crosshair drawn at ``at``, as the game shows our mouse."""
    image = play.copy()
    centre = (round(at[0]), round(at[1]))
    cv2.circle(image, centre, 11, (0, 0, 0), 2)
    cv2.circle(image, centre, 8, (0, 255, 0), 2)
    for dx, dy in ((14, 0), (0, 14)):
        ends = (centre[0] - dx, centre[1] - dy), (centre[0] + dx, centre[1] + dy)
        cv2.line(image, *ends, (0, 255, 0), 2)
    return image


def play_pictures() -> dict[str, np.ndarray]:
    """Every figure picture of the repository as a play area, some with our crosshair, and made ones."""
    found = {}
    for path in sorted(FIXTURES.glob("figure_*.*")):
        found[path.name] = picture(path.name)
    for name, frames in countdowns().items():
        found |= {f"{name} {number}": play for number, (play, _t) in enumerate(frames)}
    found["countdown + crosshair on the target"] = with_crosshair(found["figure_countdown_play.jpg"], (515, 196))
    found["countdown + crosshair elsewhere"] = with_crosshair(found["figure_countdown_play.jpg"], (120, 400))
    found["round + crosshair"] = with_crosshair(found["figure_round_play.jpg"], (300, 200))
    clip = np.load(BENCH_CLIP)["frames"]
    found |= {f"bench clip {number}": clip[number] for number in (0, 13, 26, 39)}
    found["white"] = np.full((H, W, 3), 255, np.uint8)
    found["green"] = np.full((H, W, 3), (0, 255, 0), np.uint8)  # far more than a crosshair
    return found


STANDBY_RECTS = (None, (20, 20, 448, 396), (0, 0, 758, 508), (22, 21, 448, 396), (600, 400, 448, 396), (-4, -4, 10, 10))


def picture_results(side: Side, play: np.ndarray) -> dict[str, object]:
    """Everything one side sees in one picture."""
    lock = side.lock
    results = {
        "prepare": outcome(lambda: side.motion.prepare(play)),
        "cursor_disc": outcome(lambda: side.cursor.cursor_disc(play)),
        "sized_blobs": outcome(lambda: lock.sized_blobs(play)),
        "white_blobs": outcome(lambda: lock.white_blobs(play)),
        "find_lock": outcome(lambda: lock.find_lock(play)),
        "blue_glow": outcome(lambda: lock._blue_glow(play)),
        "edge_map": outcome(lambda: side.template.edge_map(side.motion.prepare(play)[0])),
    }


    def repaired():
        disc = side.cursor.cursor_disc(play)
        blobs, labels, white = lock.sized_blobs(play)
        return [(blob[3], lock.repair_lock(labels == blob[3], white, disc)) for blob in blobs]

    results["repaired"] = outcome(repaired)
    for rect in STANDBY_RECTS:
        results[f"standby {rect}"] = outcome(lambda r=rect: lock.is_standby(play, r))
    return results


def picture_differences(name: str, play: np.ndarray) -> list[str]:
    """What differs between the two sides on one picture."""
    found: list[str] = []
    _compare_named(name, *(picture_results(side, play) for side in sides()), found)
    return found


# --- shapes --------------------------------------------------------------------------------------


def _polygon(points) -> np.ndarray:
    return np.array(points, float)


def _circle(radius: float) -> np.ndarray:
    around = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    return np.stack([radius * np.cos(around), radius * np.sin(around)], 1)


SHAPES = {
    "triangle": _polygon([(0, -52), (50, 40), (-50, 40)]),
    "square": _polygon([(-40, -40), (40, -40), (40, 40), (-40, 40)]),
    "disc": _circle(42),
    "tag": np.concatenate([_polygon([(0, -36), (52, -36), (52, 36), (0, 36)]), _circle(36)[12:37]]),
    "thin T": _polygon([(-40, -40), (40, -40), (40, -35), (3, -35), (3, 42), (-3, 42), (-3, -35), (-40, -35)]),
    "small square": _polygon([(-13, -13), (13, -13), (13, 13), (-13, 13)]),
    "chevron": _polygon([(-46, -26), (0, 14), (46, -26), (46, -8), (0, 34), (-46, -8)]),
}


def turned(shape: np.ndarray, angle: float) -> np.ndarray:
    """``shape`` turned as template.py turns: counter-clockwise on screen."""
    c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    return np.stack([c * shape[:, 0] + s * shape[:, 1], -s * shape[:, 0] + c * shape[:, 1]], 1)


def shape_mask(shape: np.ndarray, x: float, y: float, angle: float = 0.0) -> np.ndarray:
    """The play-area mask (bool) of ``shape`` at a pose."""
    mask = np.zeros((H, W), np.uint8)
    cv2.fillPoly(mask, [np.int32(np.round(turned(shape, angle) + (x, y)))], 1)
    return mask > 0


def centre_of(mask: np.ndarray) -> tuple[float, float]:
    """The centre of a mask, as the lock gives it."""
    ys, xs = np.nonzero(mask)
    return float(xs.mean()), float(ys.mean())


def _template_state(template) -> dict[str, object]:
    return {"R": template.R, "base": template.base, "aim_off": template.aim_off,
            "rotated": [template.rotated(angle) for angle in np.arange(-370.0, 400.0, 7.3)]}


def _sampler_state(sampler) -> list:
    return [sampler.turns, sampler.rim, sampler.nrm, sampler.inn, sampler.out]


def shape_results(side: Side, mask: np.ndarray, play_now: np.ndarray, play_before: np.ndarray) -> dict[str, object]:
    """What one side makes of a lock-on mask, and its cues and evidence on two fields in a row."""
    small = cv2.resize(mask.astype(np.uint8), (379, 254), interpolation=cv2.INTER_NEAREST) > 0
    template = side.template.Template(small)
    rng = np.random.default_rng(5)
    poses = np.stack([rng.uniform(-10, 390, 300), rng.uniform(-10, 264, 300), rng.uniform(-400, 400, 300)], 1)
    x, y = centre_of(small)
    results = {
        "template": plain(_template_state(template)),
        "period": plain([side.template.symmetry_period(template), side.template.symmetry_period(template, 0.89)]),
        "masks": plain([template.mask_at(*pose) for pose in poses[:40]]),
        "aims": plain([template.aim_at(*pose) for pose in poses[:40]]),
        "outline": outcome(lambda: side.own_motion.outline(template)),
    }
    sampler = side.cues.Sampler(template)
    discs = [side.cues.DiscSampler(template, thin) for thin in (False, True)]
    results["sampler"] = plain([sampler.thin, *map(_sampler_state, (sampler, *discs))])
    gray, before = side.motion.prepare(play_now)[0], side.motion.prepare(play_before)[0]
    rim = side.template.edge_map(gray)
    fill = np.clip((gray.astype(np.float32) - 120.0) / 80.0, 0, 1)
    for span, shift in ((0, 6), (15, 6)):
        results[f"fit {span}"] = outcome(lambda s=span, r=shift: template.fit(fill, rim, (x, y), 4.0, s, r))
        results[f"fit at the edge {span}"] = outcome(lambda s=span, r=shift: template.fit(fill, rim, (3.2, 5.7), 0.0, s, r))
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    flow = dis.calc(gray, before, None)
    field = side.background.bg_field(side.background.fit_background(flow, np.ones(gray.shape, bool), (x, y), 60.0))
    dif = side.cues.difference(gray, before, field)
    hidden = np.zeros(gray.shape, bool)
    hidden[90:130, 150:200] = True
    maps = side.cues.Maps(gray, np.hypot(flow[..., 0], flow[..., 1]), hidden, dif)
    results["difference"] = plain([field, dif])
    results["cues"] = plain([side.cues.cues(maps, each, poses) for each in (sampler, *discs)])
    for around in (None, (40.0, 30.0, 200.0, 170.0), (-20.0, -5.0, 30.0, 400.0)):
        evidence = side.own_motion.OwnMotion(template)  # a new one: its maps hold nothing of another look
        evidence.look(play_now, gray, before, np.array([x, y]), 40.0, around)
        results[f"evidence {around}"] = plain([evidence(poses), evidence._maps])
    return results


def shape_differences(name: str, mask: np.ndarray, play_now: np.ndarray, play_before: np.ndarray) -> list[str]:
    """What differs between the two sides on one lock-on mask."""
    found: list[str] = []
    with steady_magnitude():
        _compare_named(name, *(shape_results(side, mask, play_now, play_before) for side in sides()), found)
    return found


# --- the parts on made numbers -------------------------------------------------------------------


def _clock_run(side: Side, seed: int) -> list:
    rng, clock, out = np.random.default_rng(seed), side.motion.StepClock(), []
    for _ in range(60):
        gap = float(rng.choice([0.03, 0.033, 0.06, 0.1, 0.2, 0.4]) + rng.uniform(0, 0.004))
        disp = None if rng.random() < 0.2 else float(rng.uniform(0, 1.4) * rng.choice([0.5, 3.0, 9.0]))
        out.append((clock.dt(gap, disp), list(clock.gaps), list(clock.disps)))
    return out


def _cursor_run(side: Side, seed: int) -> list:
    rng, out = np.random.default_rng(seed), []
    cursor = side.cursor.CursorFilter((120.0, 90.0), 1.0)
    depth = cv2.distanceTransform(cv2.circle(np.zeros((254, 379), np.uint8), (150, 100), 25, 1, -1), cv2.DIST_L2, 3)
    t = 1.0
    for number in range(50):
        t += float(rng.choice([0.0, 0.02, 0.05, 0.2]))
        xy = (float(rng.uniform(-5, 384)), float(rng.uniform(-5, 259)))
        near = (150 + float(rng.normal(0, 22)), 100 + float(rng.normal(0, 22)))
        out.append(cursor.hold(xy, t) if number < 20 else cursor.aim(near, t, depth))
    out.append(cursor.aim(near, t + 1, np.zeros_like(depth)))  # no outline at all
    return out


def _layer_run(side: Side, seed: int) -> list:
    rng = np.random.default_rng(seed)
    res = rng.normal(0, 0.3, (254, 379, 2)).astype(np.float32)
    valid = rng.random((254, 379)) < 0.9
    if seed % 4:
        for x, y in ((60, 50), (300, 60), (200, 200))[: seed % 4]:  # decoys that show a second layer
            res[y - 20 : y + 20, x - 20 : x + 20] += (2.0, -1.5)
    if seed % 5 == 0:
        res[100:140, 150:190] += rng.normal(0, 4, (40, 40, 2)).astype(np.float32)
    flow = res + side.background.bg_field(rng.normal(0, 3, (24, 2)).astype(np.float32))
    few = np.zeros_like(valid)
    few[120:130, 120:130] = True
    background = side.background
    return [side.motion.remove_layer2(res, valid, (190.0, 120.0), 40.0),
            background.fit_background(flow, valid, (190.0, 120.0), 50.0),
            background.fit_background(flow, valid, (190.0, 120.0), 0.0),
            background.fit_background(flow, few, (10.0, 10.0), 5.0),
            background.sourced(flow), side.motion.field_shift(flow)]


def part_differences(seed: int) -> list[str]:
    """What differs between the two sides in the small parts, on one seed's numbers."""
    found: list[str] = []
    for name, run in (("clock", _clock_run), ("cursor", _cursor_run), ("layer", _layer_run)):
        _compare(f"{name} {seed}", *(outcome(lambda s=side, r=run: r(s, seed)) for side in sides()), found)
    return found


# --- the lock ------------------------------------------------------------------------------------


def _get(track, name):
    return track[name] if isinstance(track, dict) else getattr(track, name)


def lock_state(finder) -> object:
    """A lock finder's whole state, whatever its tracks are made of."""
    tracks = [[_get(track, name) for name in ("x", "y", "area", "first", "last", "frames", "pixels")]
              for track in finder._tracks]
    bridges = [[_get(track, name) for name in ("first", "last", "frames", "whole", "ready")]
               for track in finder._bridges]
    return plain([tracks, bridges, [list(entry) for entry in finder._seen], finder.mask, finder.bridged])


def _grey_scene(draw: Callable[[np.ndarray, int], None], count: int, fps: float = 20.0):
    frames = []
    for number in range(count):
        frame = np.full((H, W, 3), 120, np.uint8)
        draw(frame, number)
        frames.append((frame, number / fps))
    return frames


def _digit(frame, at=(380, 125), glow=(255, 200, 120)):
    x, y = at
    cv2.rectangle(frame, (x - 30, y - 35), (x + 30, y + 35), glow, -1)
    cv2.rectangle(frame, (x - 12, y - 25), (x + 12, y + 25), (255, 255, 255), -1)


def made_countdowns() -> dict[str, list[tuple[np.ndarray, float]]]:
    """Countdowns that show the lock what it meets now and then."""
    white = (255, 255, 255)

    def crosshair(frame, _k):
        cv2.circle(frame, (300, 320), 40, white, -1)
        cv2.circle(frame, (310, 320), 11, (0, 0, 0), -1)
        cv2.circle(frame, (310, 320), 8, (0, 255, 0), -1)

    def crosshair_elsewhere(frame, _k):
        cv2.circle(frame, (300, 320), 40, white, -1)
        cv2.circle(frame, (600, 420), 8, (0, 255, 0), -1)

    def pieces(frame, _k):
        cv2.rectangle(frame, (280, 300), (360, 308), white, -1)
        cv2.rectangle(frame, (316, 312), (324, 380), white, -1)

    def clipped_by_the_glow(frame, k):
        cv2.rectangle(frame, (300, 200), (310, 300), white, -1)
        if k >= 12:
            cv2.rectangle(frame, (290, 190), (320, 214), (255, 200, 120), -1)

    def only_a_digit(frame, _k):
        _digit(frame)

    def moving(frame, k):
        cv2.rectangle(frame, (200 + 6 * k, 120), (212 + 6 * k, 170), white, -1)

    def away_and_back(frame, k):
        if not 8 <= k < 20:
            cv2.rectangle(frame, (500, 300), (560, 350), white, -1)

    def two_still_ones(frame, k):
        cv2.rectangle(frame, (100, 300), (140, 340), white, -1)
        cv2.rectangle(frame, (500, 300), (560, 350), white, -1)
        if k % 5 == 4:
            frame[290:360, 490:570] = 120  # the larger one flickers

    def in_the_band(frame, k):
        cv2.rectangle(frame, (330, 100), (342, 175), white, -1)
        if k % 6 in (1, 2):
            _digit(frame, at=(348, 95))

    draws = (crosshair, crosshair_elsewhere, pieces, clipped_by_the_glow, only_a_digit, moving, away_and_back,
             two_still_ones, in_the_band)
    return {draw.__name__: _grey_scene(draw, 36) for draw in draws}


def lock_differences(name: str, frames: Sequence[tuple[np.ndarray, float]], reached: Reached | None = None) -> list[str]:
    """A lock finder of each side over a countdown: the answer and the state after every frame."""
    found: list[str] = []
    finders = [side.lock.LockFinder() for side in sides()]
    locked = False
    for number, (play, t) in enumerate(frames):
        answers = [(outcome(lambda f=finder: f.update(play, t)), lock_state(finder)) for finder in finders]
        _compare(f"{name} frame {number}", *answers, found)
        if reached is not None and gave_something(answers[0][0]) and not locked:
            locked = True
            reached.counts["locked by the second way" if finders[0].bridged else "locked by the first way"] += 1
    return found


# --- a tracker's whole state ---------------------------------------------------------------------


def _attributes(thing, names: str) -> dict[str, object]:
    return {name: plain(getattr(thing, name)) for name in names.split()}


def _cursor_state(cursor) -> object:
    covariance = cursor.P if hasattr(cursor, "P") else cursor.covariance
    smoothers = [[each.value, each.deriv, each.t] for each in (cursor.euro, cursor.fast)]
    return plain([cursor.x, covariance, cursor.t, cursor.out, smoothers])


def _fields_state(fields) -> dict[str, object]:
    state = _attributes(fields, "lock_xy lock_mask size prev prev_cross prev_text band")
    state["white"] = plain([fields.white_lo, fields.white_span])
    return state


def filter_state(pf) -> dict[str, object]:
    """A pose filter's whole state."""
    state = _attributes(pf, "lock_xy period size t_lock t_prev launched mode hold_theta hold_omega hold_t hold_fit moved "
                            "white0 white_share lite_hist faded no_contrast prev_gray f_level outlier p w dt pair_dt "
                            "step pose led vel spin mask score faded_score n_fields n_eff spread here est")
    state["prev_lit"] = plain(pf.prev_lit if hasattr(pf, "prev_lit") else pf.letters.prev_lit)
    state["lite_top"] = plain(getattr(pf, "lite_top", 0.0))
    state["clock"] = plain([pf.clock.gaps, pf.clock.disps])
    state["random"] = plain(pf.rng.bit_generator.state)
    state["cursor"] = _cursor_state(pf.cursor)
    return state | {f"fields.{name}": value for name, value in _fields_state(pf.fields).items()}


def motion_state(motion) -> dict[str, object]:
    """A motion tracker's whole state."""
    state = _attributes(motion, "size lock_mask radius kernel lock_zone lock_xy x t t_lock released pair_dt dt_used n_new "
                                "prev prev_mask moved_at mode evidence lock_white0 white0 white_n0 white_last lost_since "
                                "reacq shared neutral white_from")
    state["covariance"] = plain(motion.P if hasattr(motion, "P") else motion.covariance)
    state["look"] = plain(motion.tmpl if hasattr(motion, "tmpl") else motion.appearance.look)
    state["clock"] = plain([motion.clock.gaps, motion.clock.disps])
    return state


def tracker_state(tracker) -> dict[str, object]:
    """The state of a figure tracker of either kind, a ``SafeTracker`` included; all but the evidence maps (``same_maps``)."""
    if hasattr(tracker, "active"):
        return {"error": tracker.error, "carried": plain(tracker._fields), "state": plain(tracker._state),
                "state_at": plain(tracker._state_at), **tracker_state(tracker.active)}
    if tracker.kind == "filter":
        state = _attributes(tracker, "round size proposals restarts jumps base far motion_prev n_seen quiet out")
        state |= {f"pf.{name}": value for name, value in filter_state(tracker.pf).items()}
        if tracker.motion is not None:
            state |= {f"motion.{name}": value for name, value in motion_state(tracker.motion).items()}
        return state
    state = _attributes(tracker, "size period round fields scans flips _flip_run out poses velocities costs seen gray t "
                                 "pair_dt _everywhere")
    state["greys"] = plain(tracker._grays if hasattr(tracker, "_grays") else tracker._greys.by_time)
    if not tracker.launched:
        state |= {f"start.{name}": value for name, value in filter_state(tracker.start).items()}
    return state


def same_maps(trackers) -> bool:
    """True unless two path trackers' evidence maps (18 MB each) differ in any bit."""
    active = [getattr(tracker, "active", tracker) for tracker in trackers]
    if any(tracker.kind != "paths" for tracker in active):
        return True
    old, new = (tracker.evidence._maps.view(np.int32) for tracker in active)
    return bool(np.array_equal(old, new))


def solver_view(tracker) -> list:
    """What figure_solver.py reads of a tracker after an update (the timings by their names only)."""
    return [tracker.kind, tracker.fields, tracker.launched, tracker.aim_state(), tracker.snapshot(), tracker.describe(),
            tracker.counters(), sorted(tracker.timings)]


# --- one tracker of each side over a round -------------------------------------------------------


class Match:
    """A tracker of each side, fed the same frames."""

    def __init__(self, name: str, kind: str, lock: tuple[tuple[float, float], np.ndarray, float], sides_=None):
        self.name, self.kind = name, kind
        self.differences: list[str] = []
        self.updates = self.fields = self.raised = 0
        self.trackers: list = []
        said = []
        for side in sides_ or sides():
            said.append(outcome(lambda s=side: self.trackers.append(s.choice.make_tracker(*lock, kind))))
        _compare(f"{name} {kind} made", *said, self.differences)
        _compare(f"{name} {kind} start", *map(tracker_state, self.trackers), self.differences)

    def update(self, play: np.ndarray, t: float, earlier: Sequence[tuple[np.ndarray, float]] = ()) -> tuple[float, float]:
        """One frame through both; legacy's point."""
        before = self.trackers[0].fields
        answers = [outcome(lambda k=tracker: k.update(play, t, earlier)) for tracker in self.trackers]
        label = f"{self.name} {self.kind} update {self.updates}"
        _compare(label, *answers, self.differences)
        _compare(f"{label} view", *(outcome(lambda k=tracker: solver_view(k)) for tracker in self.trackers),
                 self.differences)
        _compare_named(f"{label} state", *(tracker_state(k) for k in self.trackers), self.differences)
        if not same_maps(self.trackers):
            self.differences.append(f"{label} evidence maps")
        self.updates += 1
        self.raised += answers[0][0] == "raised"
        self.fields += self.trackers[0].fields != before
        return self.trackers[0].out


# --- drawn rounds --------------------------------------------------------------------------------


def _across(t: float) -> tuple[float, float, float]:
    """Right across the decoy in the middle of the field, turning."""
    return 250 + 130 * t, 205 + 25 * t, 60 * t


def _bouncing(t: float) -> tuple[float, float, float]:
    """Into the right wall and the bottom one, and back."""
    def fold(value, low, high):
        span = high - low
        rest = (value - low) % (2 * span)
        return low + (rest if rest <= span else 2 * span - rest)
    return fold(560 + 230 * t, 30, W - 30), fold(330 + 190 * t, 30, H - 30), 25 * t


def _still(_t: float) -> tuple[float, float, float]:
    return 250.0, 330.0, 0.0


def _turning_in_place_then_away(t: float) -> tuple[float, float, float]:
    return 300 + 90 * max(0.0, t - 1.0), 300 - 50 * max(0.0, t - 1.0), 40 * t


def _under_start(t: float) -> tuple[float, float, float]:
    return 300 + 70 * t, 150 + 12 * t, 20 * t


def _turning_round(t: float) -> tuple[float, float, float]:
    """A steady walk; at 1.2 s the shape is suddenly turned by 130 degrees."""
    return 230 + 60 * t, 200 + 20 * t, 130.0 if t > 1.2 else 0.0


def _leaping(t: float) -> tuple[float, float, float]:
    """A steady walk with a leap to another place at 1.4 s."""
    x, y, angle = 180 + 70 * t, 180 + 30 * t, 30 * t
    return (x + 260, y + 120, angle) if t > 1.4 else (x, y, angle)


@dataclass(frozen=True)
class Script:
    """One drawn round: stone and decoys pan as one layer, one shape waits white, launches, fades and moves."""

    path: Callable[[float], tuple[float, float, float]] = _across
    shape: str = "triangle"
    seconds: float = 3.0
    fps: float = 30.0
    wait_s: float = 0.5
    fade_s: float = 0.6
    pan: tuple[float, float] = (38.0, 22.0)
    hidden: tuple[float, float] = (99.0, 99.0)  # the shape is not drawn from .. to
    start_text: tuple[float, float] = (99.0, 99.0)  # START and its glow from .. to
    gap: tuple[float, float] = (99.0, 99.0)  # no picture from .. to
    burst: tuple[float, float] = (99.0, 99.0)  # a tooltip flickers over the shape from .. to
    second_layer: tuple[float, float] = (0.0, 0.0)  # px/s: the decoys' insides move so against the stone
    crosshair: bool = True  # drawn at the point legacy last gave, as in a round
    every: int = 1  # an update takes this many frames
    repeat: int = 1  # the capture delivers each drawn field this often
    earlier: bool = True
    breaks_at: int | None = None  # the path tracker raises from this field on (0: while the target waits, -1: when made)
    stand_in: bool = False  # what raises is no PathTracker but something that acts like one, in its ``breaks_at``-th update


SCRIPTS = {
    "across a decoy": Script(),
    "square": Script(shape="square", path=_bouncing, seconds=3.4),
    "disc": Script(shape="disc", path=_across),
    "disc, long steps": Script(shape="disc", path=_bouncing, every=3),
    "tag turning in place": Script(shape="tag", path=_turning_in_place_then_away, seconds=3.2),
    "thin T": Script(shape="thin T", path=_across),
    "thin T, long steps": Script(shape="thin T", path=_bouncing, every=4),
    "chevron under START": Script(shape="chevron", path=_under_start, start_text=(0.0, 1.5)),
    "long steps": Script(every=4, seconds=3.6),
    "long steps without the frames between": Script(every=4, seconds=3.6, earlier=False),
    "very long steps": Script(path=_bouncing, every=11, seconds=4.5),
    "each field twice": Script(repeat=2, every=5, fps=60.0),
    "each field twice, updates of three": Script(repeat=2, every=3, fps=40.0, seconds=2.4),
    "small, under the crosshair": Script(shape="small square", seconds=2.4),
    "turned round at once": Script(shape="chevron", path=_turning_round, seconds=3.0),
    "hidden and found again": Script(hidden=(1.6, 2.3), seconds=3.6),
    "leaps away": Script(path=_leaping, seconds=3.4),
    "half a second without a picture": Script(gap=(1.5, 2.0), seconds=3.2),
    "a tooltip over it": Script(burst=(2.2, 2.35), seconds=3.2),
    "a second layer in the decoys": Script(second_layer=(95.0, -70.0), seconds=2.6),
    "never moves": Script(path=_still, fade_s=99.0, seconds=8.0, fps=9.0),
    "fades where it stands": Script(path=_still, seconds=2.6),
    "breaks while it waits": Script(breaks_at=0, seconds=2.2),
    "breaks when it is made": Script(breaks_at=-1, seconds=1.6),
    "breaks after the launch": Script(breaks_at=12, seconds=3.0),
    "breaks at once after the launch": Script(breaks_at=1, seconds=2.0, every=3),
    "a stand-in breaks while it waits": Script(breaks_at=5, stand_in=True, seconds=1.8),
    "a stand-in breaks after the launch": Script(breaks_at=33, stand_in=True, seconds=2.4),
    "breaks, round shape": Script(breaks_at=9, seconds=2.4, shape="disc"),
}
DECOYS = ((130, 120, 10), (300, 400, 70), (560, 110, 40), (640, 380, 100), (420, 250, 25))
EDGE = 400


class DrawnRound:
    """Draws a ``Script``'s fields."""

    def __init__(self, script: Script):
        self.script = script
        self.shape = SHAPES[script.shape]
        noise = np.random.default_rng(4).integers(0, 255, (H + 2 * EDGE, W + 2 * EDGE), np.uint8)
        stone = cv2.normalize(cv2.GaussianBlur(noise, (0, 0), 7), None, 80, 200, cv2.NORM_MINMAX)
        self.stone = cv2.merge([np.uint8(stone * k) for k in (0.55, 0.8, 1.0)])
        self.inside = np.zeros(self.stone.shape[:2], np.uint8)
        for x, y, angle in DECOYS:
            points = turned(self.shape, angle) + (x + EDGE, y + EDGE)
            self._relief(self.stone, points)
            cv2.fillPoly(self.inside, [np.int32(np.round(points))], 1)

    @staticmethod
    def _relief(image, points):
        """The game's double outline."""
        for shift, colour in ((0, (70, 110, 140)), (1, (190, 225, 240))):
            cv2.polylines(image, [np.int32(np.round((points + shift * 2) * 8))], True, colour, 2, cv2.LINE_AA, 3)

    def _shifted(self, image, t, extra=(0.0, 0.0), flags=cv2.INTER_LINEAR):
        dx = EDGE + self.script.pan[0] * t + extra[0] * t
        dy = EDGE + self.script.pan[1] * t + extra[1] * t
        return cv2.warpAffine(image, np.float32([[1, 0, -dx], [0, 1, -dy]]), (W, H), flags=flags)

    def pose(self, t: float) -> tuple[float, float, float]:
        """Where the shape is at ``t``."""
        return self.script.path(max(0.0, t - self.script.wait_s))

    def frame(self, t: float) -> np.ndarray:
        """The play area at ``t``, without our crosshair."""
        script = self.script
        image = self._shifted(self.stone, t)
        if any(script.second_layer):
            window = self._shifted(self.inside, t, flags=cv2.INTER_NEAREST) > 0
            image[window] = self._shifted(self.stone, t, script.second_layer)[window]
        if script.start_text[0] <= t <= script.start_text[1]:
            cv2.putText(image, "START", (255, 165), cv2.FONT_HERSHEY_SIMPLEX, 2.6, (255, 190, 110), 26, cv2.LINE_AA)
            cv2.putText(image, "START", (255, 165), cv2.FONT_HERSHEY_SIMPLEX, 2.6, (255, 255, 255), 9, cv2.LINE_AA)
        if not script.hidden[0] <= t <= script.hidden[1]:
            image = self._with_shape(image, t)
        if script.burst[0] <= t <= script.burst[1]:
            x, y, _ = self.pose(t)
            flicker = 255 if round(t * script.fps) % 2 else 0
            cv2.rectangle(image, (int(x) - 90, int(y) - 70), (int(x) + 90, int(y) + 70), (flicker,) * 3, -1)
        return image

    def _with_shape(self, image, t):
        x, y, angle = self.pose(t)
        points = turned(self.shape, angle) + (x, y)
        white = float(np.clip(1 - (t - self.script.wait_s) / self.script.fade_s, 0, 1))
        fill = image.copy()
        cv2.fillPoly(fill, [np.int32(np.round(points))], (255, 255, 255))
        image = cv2.addWeighted(fill, white, image, 1 - white, 0)
        self._relief(image, points)
        return image

    def lock(self) -> tuple[tuple[float, float], np.ndarray, float]:
        """The lock-on at t = 0."""
        mask = shape_mask(self.shape, *self.pose(0.0))
        return centre_of(mask), mask, 0.0


def _stand_in(real, breaks_at: int):
    """Something that acts like the path tracker ``real`` and is none: its ``breaks_at``-th update raises."""

    class StandIn:
        def __init__(self, *lock):
            self.inner, self.updates = real(*lock), 0

        def __getattr__(self, name):
            return getattr(self.__dict__["inner"], name)

        def update(self, *frame):
            self.updates += 1
            if self.updates == breaks_at:
                raise ValueError("broken")
            return self.inner.update(*frame)

    return StandIn


class _Breaks:
    """Makes the path tracker of both sides raise, as a script asks."""

    def __init__(self, breaks_at: int | None, both: tuple[Side, Side], *, stand_in: bool = False):
        self.breaks_at, self.both, self.stand_in, self._saved = breaks_at, both, stand_in, []

    def __enter__(self):
        if self.breaks_at is None:
            return self
        if self.stand_in:
            for side in self.both:
                self._saved.append((side.choice, "PathTracker", side.choice.PathTracker, True))
                side.choice.PathTracker = _stand_in(side.paths.PathTracker, self.breaks_at)
            return self
        name = {0: "_wait", -1: "__init__"}.get(self.breaks_at, "_follow")
        for side in self.both:
            tracker = side.paths.PathTracker
            own = name in vars(tracker)
            self._saved.append((tracker, name, getattr(tracker, name), own))
            setattr(tracker, name, self._breaking(getattr(tracker, name)))
        return self

    def _breaking(self, real):
        calls = Counter()

        def breaks(tracker, *args, **kwargs):
            calls["all"] += 1
            if calls["all"] >= max(self.breaks_at, 1):
                raise ValueError("broken")
            return real(tracker, *args, **kwargs)

        return breaks

    def __exit__(self, *_exception):
        for tracker, name, real, own in self._saved:
            if own:
                setattr(tracker, name, real)
            else:
                delattr(tracker, name)


def script_differences(name: str, script: Script, kind: str, reached: Reached | None = None) -> Match:
    """Both sides over one drawn round."""
    drawn, both = DrawnRound(script), sides()
    with steady_magnitude(), _Breaks(script.breaks_at, both, stand_in=script.stand_in), (reached or Reached()).watching(both[0]):
        match = Match(name, kind, drawn.lock(), both)
        recent: collections.deque = collections.deque(maxlen=RECENT + 1)
        point, last = None, None
        for number in range(int(script.seconds * script.fps)):
            t = number / script.fps
            if script.gap[0] <= t < script.gap[1]:
                continue
            if last is None or number % script.repeat == 0:
                last = drawn.frame(t)
                if script.crosshair and point is not None:
                    last = with_crosshair(last, point)
            recent.append((last, t))
            if number % script.every == 0:
                point = match.update(last, t, list(recent)[:-1] if script.earlier else ())
    return match


INTERRUPTED = ("flow", "fit", "layer")


def _interrupt(side: Side, tracker, stage: str, call: int) -> Callable[[], None]:
    """Make the ``call``-th flow, background fit or layer removal of a filter tracker's motion tracker raise; gives the undo."""
    motion, calls = tracker.motion, Counter()

    def once(real):
        def raising(*args):
            calls["all"] += 1
            if calls["all"] == call:
                raise RuntimeError("interrupted")
            return real(*args)
        return raising

    if stage == "flow":
        real = motion.dis
        motion.dis = type("Flow", (), {"calc": staticmethod(once(real.calc))})()
        return lambda: None
    if stage == "fit":
        if side.name == "legacy":
            motion._background = once(motion._background)
        else:
            motion._background.fit = once(motion._background.fit)
        return lambda: None
    home = side.motion if side.name == "legacy" else importlib.import_module("maple_solver.figure.motion")
    kept = home.remove_layer2
    home.remove_layer2 = once(kept)
    return lambda: setattr(home, "remove_layer2", kept)


def interrupted_differences(stage: str, call: int) -> tuple[list[str], int]:
    """The filter tracker when its motion tracker raises in the middle of an update, and in the updates after it.

    (what differs, how many updates raised).
    """
    drawn, both = DrawnRound(Script()), sides()
    match = Match(f"{stage} {call}", "filter", drawn.lock(), both)
    undo = [_interrupt(side, tracker, stage, call) for side, tracker in zip(both, match.trackers, strict=True)]
    try:
        for number in range(42):
            match.update(drawn.frame(number / 30), number / 30)
    finally:
        for each in undo:
            each()
    return match.differences, match.raised


def take_over_lines(breaks_at: int) -> list[list[tuple[str, ...]]]:
    """Per side, what is printed when the tracker is made and in each update, for a path tracker that breaks."""
    drawn, both, said = DrawnRound(Script()), sides(), []
    with _Breaks(breaks_at, both):
        for side in both:
            made: list = []
            lines = [outcome(lambda s=side, m=made: m.append(s.choice.make_tracker(*drawn.lock(), "paths")))[2]]
            for number in range(30):
                t = number / 30
                lines.append(outcome(lambda m=made, t=t: m[0].update(drawn.frame(t), t))[2])
            said.append(lines)
    return said


TAKE_OVER_LINE = "[FigureSolver] path tracker failed (ValueError: broken): the filter goes on"


def unreadable_answers() -> list[tuple[str, object, object]]:
    """(what, legacy's answer, the new side's) of a first update with a grey, a tiny and a missing picture."""
    lock, answers = DrawnRound(Script()).lock(), []
    pictures = {"grey": np.zeros((H, W), np.uint8), "tiny": np.zeros((40, 60, 3), np.uint8), "none": None}
    for kind in KINDS:
        for name, play in pictures.items():
            trackers = [side.choice.make_tracker(*lock, kind) for side in sides()]
            old, new = (outcome(lambda k=tracker, p=play: k.update(p, 0.1)) for tracker in trackers)
            answers.append((f"{kind}, {name}", old, new))
    return answers


@contextlib.contextmanager
def shifted_magnitude(rng: np.random.Generator) -> Iterator[None]:
    """Inside the block ``cv2.magnitude`` gets its arrays at another random place in memory at every call.

    The worst an allocator can do: within one process it mostly puts the same arrays at the same alignment.
    """
    real = cv2.magnitude

    def shifted(x, y):
        arrays = []
        for values in (x, y, x):
            room = _aligned((values.size + ALIGNMENT,))
            start = int(rng.integers(0, ALIGNMENT // 4))
            arrays.append(room[start : start + values.size].reshape(values.shape))
            arrays[-1][...] = values
        return real(*arrays)

    cv2.magnitude = shifted
    try:
        yield
    finally:
        cv2.magnitude = real


@dataclass
class Apart:
    """How far a path tracker with shifted arrays was from one with steady arrays, on the same frames."""

    updates: int = 0
    costs_differ: int = 0  # updates after which the paths' costs were not the same to the bit
    paths_differ: int = 0  # ... after which the paths' poses were not the same
    distances_px: list[float] = field(default_factory=list)  # between the cursor points


def unsteady_distances(frames, lock, make_steady, make_shifted, seed: int = 0) -> Apart:
    """Two path trackers over the same frames, one with ``cv2.magnitude`` held steady and one with it shifted."""
    steady, shifted, apart, rng = make_steady(*lock), make_shifted(*lock), Apart(), np.random.default_rng(seed)
    recent: collections.deque = collections.deque(maxlen=RECENT + 1)
    for play, t in frames:
        recent.append((play, t))
        earlier = list(recent)[:-1]
        with steady_magnitude():
            here = steady.update(play, t, earlier)
        with shifted_magnitude(rng):
            there = shifted.update(play, t, earlier)
        if not steady.launched or not shifted.launched:
            continue
        apart.updates += 1
        apart.costs_differ += not np.array_equal(steady.costs, shifted.costs)
        apart.paths_differ += not np.array_equal(steady.poses, shifted.poses)
        apart.distances_px.append(float(np.hypot(here[0] - there[0], here[1] - there[1])))
    return apart


def bench_clip_match(kind: str, every: int = 1) -> Match:
    """Both sides over the bundled recorded frames."""
    clip = np.load(BENCH_CLIP)
    frames, times = clip["frames"], clip["times"]
    lock = (tuple(float(v) for v in clip["lock"]), clip["mask"].astype(bool), float(clip["t0"]))
    match = Match(f"bench clip every {every}", kind, lock)
    with steady_magnitude():
        for number in range(0, len(frames), every):
            earlier = [(frames[k], float(times[k])) for k in range(max(0, number - RECENT), number)]
            match.update(frames[number], float(times[number]), earlier)
    return match


# --- what happened -------------------------------------------------------------------------------


class Reached:
    """Counts, on the legacy side, how often each rare thing happened."""

    def __init__(self):
        self.counts: Counter = Counter()

    @contextlib.contextmanager
    def watching(self, legacy: Side) -> Iterator[Reached]:
        """Count what legacy does inside the block. Its answers are not changed."""
        saved = []
        for owner, name, note in self._hooks(legacy):
            real = vars(owner)[name]
            saved.append((owner, name, real))
            noting = self._noting(getattr(owner, name), note)
            setattr(owner, name, staticmethod(noting) if isinstance(real, staticmethod) else noting)
        try:
            yield self
        finally:
            for owner, name, real in reversed(saved):
                setattr(owner, name, real)

    @staticmethod
    def _noting(real, note):
        def noting(*args, **kwargs):
            result = real(*args, **kwargs)
            note(result, *args)
            return result
        return noting

    def _hooks(self, legacy: Side):
        """(owner, function, what to note of (its result, *its arguments))."""
        count = self.counts

        def note(name, happened=lambda *_all: True):
            def noted(*result_and_args):
                count[name] += bool(happened(*result_and_args))
            return noted

        joined: dict[str, np.ndarray] = {}

        def joined_paths(result, *_args):
            joined["came"], joined["went"] = result

        def extended(_result, _tracker, _expected, poses, _gains, steps, _behind):
            """A path that was kept although its step is too long for a move."""
            step = poses[joined["went"], :2] - joined["from"][joined["came"], :2]
            limit = legacy.paths.MAX_SPEED + legacy.paths.SNAP / steps
            count["paths: a jump kept"] += bool((np.hypot(*step.T) / steps > limit).any())

        def paired_paths(result, tracker, _gray, t, earlier):
            """Measured against a frame that was handed over and that the tracker had not solved."""
            if result is not tracker.gray:
                count["paths: motion against an earlier frame"] += any(abs((t - at) - tracker.pair_dt) < 1e-12
                                                                      for _play, at in earlier)

        def walls(result, tracker, steps):
            joined["from"] = tracker.poses.copy()
            count["paths: turned back at a wall"] += bool(
                (np.abs(result[:, :2] - (tracker.poses + tracker.velocities * steps)[:, :2]) > 1e-6).any())

        def scanned(_result, tracker, _expected, reach, lost):
            count["paths: the whole field searched"] += bool(lost)
            count["paths: wide cells after a long step"] += reach > 5 * legacy.paths.CELL

        def angles(_result, tracker):
            count["paths: turned to another angle"] += tracker.flips > getattr(tracker, "_flips_seen", 0)
            count["paths: another angle ahead once"] += tracker._flip_run == 1
            tracker._flips_seen = tracker.flips

        def measured(_result, motion, *_args):
            count[f"motion: {motion.mode}"] += 1

        def filtered(_result, pf, *_args):
            count["filter: motion taken for an outlier"] += pf.outlier
            count["filter: faded"] += pf.faded
            count["filter: a thin shape"] += pf.smp.thin
            count["filter: a cue hidden at the pose"] += not (pf.here["ok_fill"][0] and pf.here["ok_rim"][0])

        def held(result, pf, *_args):
            if result:
                count["filter: waits"] += 1
                return
            t = _args[2]
            overtime = t - pf.t_lock > legacy.pose_filter.LAUNCH_TIMEOUT_S
            count["filter: launched, it moved" if pf.moved >= 2 else
                  "filter: launched, time was up" if overtime else "filter: launched, its white had gone"] += 1

        def paired(_result, tracker, earlier, _gray, t):
            if tracker.pf.pair_dt is not None:
                count["filter: motion against an earlier frame"] += 1
                newest = max(at for _play, at in earlier if t - at >= legacy.tracker.PAIR_MIN_S)
                count["filter: a repeated frame passed over"] += abs((t - newest) - tracker.pf.pair_dt) > 1e-9

            elif tracker.pf.p is not None and any(at > tracker.pf.t_prev for _play, at in earlier):
                count["filter: earlier frames, but no news in them"] += 1

        def predicted(_result, _pf, dt):
            count["filter: a long step taken as several"] += round(dt / legacy.pose_filter.FIELD_S) > 1

        def checked(_result, tracker, _t):
            count["filter: the motion tracker jumped"] += tracker.quiet == legacy.tracker.PROPOSE_SETTLE

        def layer(result, res, *_args):
            count["a second layer removed"] += result is not res

        def lit(_result, _pf, _play, invalid):
            count["filter: START's letters hidden"] += bool(invalid.any())

        paths, pose, motion, choice = (legacy.paths.PathTracker, legacy.pose_filter.PoseFilter,
                                       legacy.motion.MotionTracker, legacy.choice.SafeTracker)
        hooks = [
            (paths, "_expected", walls), (paths, "_extend", extended), (paths, "_spread", joined_paths),
            (paths, "_pair", paired_paths), (paths, "_candidates", scanned),
            (paths, "_check_angle", angles), (pose, "_estimate", filtered), (pose, "_holding", held),
            (pose, "_predict", predicted), (pose, "_propose", note("filter: a second opinion taken")),
            (pose, "_without_glow", lit), (motion, "_measure", measured),
            (motion, "_reacquire", note("motion: a far peak seen", lambda _r, m, *_a: m.reacq is not None)),
            (legacy.motion.StepClock, "_steps", note("clock: several game frames", lambda r, *_a: r > 1)),
            (legacy.tracker.FigureTracker, "_pair", paired), (legacy.tracker.FigureTracker, "_check_speed", checked),
            (legacy.tracker.FigureTracker, "_restart_motion", note("filter: the motion tracker restarted")),
            (legacy.background, "remove_layer2", layer),
            (legacy.cursor, "_inside", note("the point pulled inside", lambda r, point, _d: r is not point)),
            (choice, "_note", note("the path tracker failed")),
            (choice, "_hand_over", note("taken over after the launch", lambda _r, s, _t: s._state is not None)),
            (legacy.lock, "most_complete", note("lock: an earlier, whole mask", lambda r, now, _e: r is not now)),
            (legacy.lock, "repair_lock", note("lock: a blob made whole", lambda r, blob, *_a: r.sum() > blob.sum())),
        ]
        return hooks


# --- recorded rounds -----------------------------------------------------------------------------


def recordings_folder() -> Path | None:
    """``bubut/datasets/raw_recordings`` beside this repository or its worktrees, None where there is none."""
    for parent in ROOT.parents:
        folder = parent / "bubut" / "datasets" / "raw_recordings"
        if folder.is_dir():
            return folder
    return None


def recorded_rounds() -> list[Path]:
    """The folder of every recorded figure round's ``frames.jsonl``, each round once (read only)."""
    root = recordings_folder()
    if root is None:
        return []
    found: dict[str, Path] = {}
    for pattern in ("*/*_figure", "other_bots/*/*/*/*_figure"):
        for folder in sorted(root.glob(pattern)):
            for place in (folder, folder / "burst"):
                index = place / "frames.jsonl"
                if index.is_file():
                    found.setdefault(hashlib.sha256(index.read_bytes()).hexdigest(), place)  # one zip holds some twice
                    break
    return list(found.values())


def round_frames(place: Path) -> Iterator[tuple[np.ndarray, float]]:
    """(play area, capture time) of a recorded round, read one at a time; a picture that does not open raises."""
    with (place / "frames.jsonl").open(encoding="utf-8") as index:
        for line in index:
            row = json.loads(line)
            if row.get("whole_screen") or tuple(row["window"][2:]) != WINDOW:
                continue  # the standby window, or the screen after the round
            yield np.ascontiguousarray(picture_at(place / row["file"])[PLAY]), float(row["captured_at"])


def picture_at(path: Path) -> np.ndarray:
    """The picture at ``path``."""
    image = cv2.imread(str(path))
    if image is None:
        raise FileNotFoundError(path)
    return image


@dataclass
class RoundReport:
    """What a recorded round's comparison covered."""

    frames: int = 0
    updates: Counter = field(default_factory=Counter)  # per tracker and pace
    fields: Counter = field(default_factory=Counter)
    lock: tuple[float, float] | None = None
    points: dict[str, dict[float, tuple[float, float]]] = field(  # legacy's at the first pace: kind -> capture time -> xy
        default_factory=lambda: {kind: {} for kind in KINDS})
    differences: list[str] = field(default_factory=list)


def round_differences(place: Path, update_s: Sequence[float] = (0.0, 0.1), reached: Reached | None = None) -> RoundReport:
    """One recorded round through the lock and then both trackers of both sides, once per pace.

    ``update_s``: how long an update takes (0: every frame is solved); the frames skipped meanwhile are
    handed over as the solver hands them (``earlier``). A round whose recording holds no lock-on (it began
    too late) is tracked from its first frame with the mask the bot locked on to live.
    """
    report = _tracked(place, update_s, reached, None)
    if report.lock is None and (lock := lock_given_live(place)) is not None:
        found = report.differences
        report = _tracked(place, update_s, reached, lock)
        report.differences += found
    return report


def _tracked(place: Path, update_s: Sequence[float], reached: Reached | None, given) -> RoundReport:
    """One pass over a round; ``given``: the lock (xy, mask) to start with, None to find it."""
    report, both = RoundReport(), sides()
    finders = [side.lock.LockFinder() for side in both]
    recent: collections.deque = collections.deque(maxlen=RECENT + 1)
    matches: list[tuple[float, Match]] = []
    due: dict[int, float] = {}
    with steady_magnitude(), (reached or Reached()).watching(both[0]):
        for play, t in round_frames(place):
            recent.append((play, t))
            report.frames += 1
            if not matches and given is not None:
                report.lock = given[0]
                matches = _matches(place, (*given, t), both, update_s)
            elif not matches:
                locks = [(outcome(lambda f=finder: f.update(play, t)), lock_state(finder)) for finder in finders]
                _compare(f"{place} lock frame {report.frames}", *locks, report.differences)
                if gave_something(locks[0][0]):
                    report.lock = centre_of(finders[0].mask)
                    matches = _matches(place, (report.lock, finders[0].mask, t), both, update_s)
                continue
            for number, (pace, match) in enumerate(matches):
                if t < due.get(number, 0.0):
                    continue
                due[number] = t + pace
                point = match.update(play, t, list(recent)[:-1])
                if pace == update_s[0]:
                    report.points[match.kind][t] = point
    for pace, match in matches:
        report.updates[f"{match.kind} {pace}"] += match.updates
        report.fields[f"{match.kind} {pace}"] += match.fields
        report.differences += match.differences
    return report


def _matches(place: Path, lock, both, update_s: Sequence[float]) -> list[tuple[float, Match]]:
    return [(pace, Match(place.name, kind, lock, both)) for pace in update_s for kind in KINDS]


def lock_given_live(place: Path) -> tuple[tuple[float, float], np.ndarray] | None:
    """(centre, mask) of the lock the bot had in the round, None where it kept none."""
    path = (place.parent if place.name == "burst" else place) / "lock_mask.png"
    if not path.is_file():
        return None
    picture_of_it = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if picture_of_it is None:
        raise FileNotFoundError(f"{path} does not open")
    mask = picture_of_it > 0
    return centre_of(mask), mask


def live_log(place: Path) -> tuple[dict, list[dict]]:
    """(summary, rows) the bot wrote in the round; empty where it wrote none."""
    folder = place.parent if place.name == "burst" else place
    summary, log = folder / "summary.json", folder / "solver.jsonl"
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line] if log.is_file() else []
    return (json.loads(summary.read_text(encoding="utf-8")) if summary.is_file() else {}), rows


def agreement_with_live(report: RoundReport, summary: dict, rows: Sequence[dict]) -> str:
    """How the replay compares with what the bot logged in the round, in words: the lock, and the tracker's points.

    The points are not a comparison of code: live, the solver skipped other frames than a replay does,
    some of its frames are not in the recording, and older rounds were played by older code. The tracker
    is the one that played (rounds from before there were two: the filter).
    """
    if not summary.get("lock") or report.lock is None:
        return "no lock to compare"
    same = [round(v, 1) for v in report.lock] == [round(v, 1) for v in summary["lock"]]
    kind = summary.get("tracker") or "filter"
    points = report.points[kind]
    far = np.array([float(np.hypot(points[row["t"]][0] - row["est"][0], points[row["t"]][1] - row["est"][1]))
                    for row in rows if row.get("est") and row["t"] in points])
    words = f"{'the same lock' if same else 'another lock'} as live ({kind}, {summary.get('result')})"
    if not far.size:
        return f"{words}, no common times"
    return f"{words}, {far.size} common times, median {np.median(far):.1f} px apart, {(far < 10).mean():.0%} within 10 px"
