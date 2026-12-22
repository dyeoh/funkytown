"""The pictures, shuffles, rounds and comparisons the Violetta parity tests and the live check share.

No pytest here: ``tests/live/solver/violetta_check.py`` runs on a VM with plain Python.

The real data in the repository are the Violetta pictures and figure lists in
``tests/fixtures/lie_detector`` (three real answer-window crops, three simulator windows, the
Maple2 round of 2026-12-02 frame by frame, 18 real shuffles, four of them of two moves). The
recorded rounds themselves are outside it (``recorded_rounds``), on the development PC only.
Made shuffles and scripts add the edges: figures missed, merged and made up, empty and jumbled
frames, cyan flickers, missed answer windows, a window that goes.

Each comparison returns a list of differences, empty when legacy and new agree in every number
(floats to the bit, and of the same type), in what they raise and in the ``[Violetta]`` lines:

* ``picture_differences``: one window crop: the buttons, the frame sprite, both faces at every
  slot, the reveal reader's sums and slot, the network's figures;
* ``shuffle_differences``: one shuffle's figure frames: the tracklets, the fit of one move at both
  walk lengths, where it would be cut, the fit of several moves, what is observed and tracked, the
  two passes, the answer;
* ``script_differences``: a tracker on scripted figures and windows: every update's answer and the
  tracker's whole state after it;
* ``round_differences``: a recorded round's crops, one at a time, through each side's own network
  and tracker: the figures, the answer and the state at every frame.

A side is a pair of modules, the fit and the tracker. Legacy is the frozen copy (both in one
module); the new side is ``src.detection.violetta_fit`` and ``src.detection.violetta_tracker``,
the adapters over ``maple_solver.violetta``.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import hashlib
import io
import json
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lie_detector"
MACHINES = ("maple", "maple2", "malaysia")
NOT_COMPARED = {"missed_gap_s"}  # the new TurnResult's one more field: legacy only printed it (compared as a line)
FPS = 27.0
LINE = "[Violetta]"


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
    if dataclasses.is_dataclass(value):
        names = [each.name for each in dataclasses.fields(value) if each.name not in NOT_COMPARED]
        return (type(value).__name__, tuple((name, plain(getattr(value, name))) for name in names))
    raise TypeError(f"no plain form for {type(value).__name__}")


def outcome(call: Callable[[], object]) -> object:
    """What a call gave, made plain: its value, or the type of what it raised; and the lines legacy prints."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        try:
            answer = ("value", plain(call()))
        except Exception as error:  # noqa: BLE001 (raising is part of what legacy does)
            answer = ("raised", type(error).__name__)
    return (*answer, tuple(line for line in said.getvalue().splitlines() if line.startswith(LINE)))


@dataclass
class Side:
    """One side's modules: ``fit`` (the global fit) and ``tracker`` (the rest)."""

    name: str
    fit: object
    tracker: object


def sides(legacy) -> tuple[Side, Side]:
    """(legacy, new): the frozen copy and today's adapters."""
    from src.detection import violetta_fit, violetta_tracker

    return Side("legacy", legacy, legacy), Side("new", violetta_fit, violetta_tracker)


def _short(value: object) -> str:
    text = str(value)
    return text if len(text) <= 300 else text[:300] + "..."


def _compare(label: str, old: object, new: object, found: list[str]) -> None:
    if old != new:
        found.append(f"{label}: legacy {_short(old)} / new {_short(new)}")


# --- the modules ---------------------------------------------------------------------------------


def legacy_names(legacy) -> dict[str, list[str]]:
    """The names each of legacy's two modules defined at its top level: {"fit": [...], "tracker": [...]}.

    The frozen copy holds both in one file: a line names the start of each part. Imports are not counted.
    """
    source = Path(legacy.__file__).read_text(encoding="utf-8")
    second = source[: source.index("# --- src/detection/violetta_tracker.py")].count("\n") + 1
    names: dict[str, list[str]] = {"fit": [], "tracker": []}
    for node in ast.parse(source).body:
        part = names["fit" if node.lineno < second else "tracker"]
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            part.append(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            part += [target.id for target in targets if isinstance(target, ast.Name)]
    return names


# --- pictures ------------------------------------------------------------------------------------


def picture(name: str) -> np.ndarray:
    """A fixture picture as OpenCV reads it."""
    image = cv2.imread(str(FIXTURES / name))
    assert image is not None, name
    return image


def window_pictures() -> dict[str, np.ndarray]:
    """Every Violetta window crop of the repository, and pictures that are none or are not whole."""
    names = sorted(path.name for path in FIXTURES.glob("violetta_*.png"))
    pictures = {name: picture(name) for name in names}
    whole = pictures["violetta_reveal.png"]
    height, width = whole.shape[:2]
    rng = np.random.default_rng(11)
    pictures |= {
        "passed_notice_violetta.png": picture("passed_notice_violetta.png"),
        "game frame": picture("starburst_round.jpg"),
        "made/black": np.zeros_like(whole),
        "made/white": np.full_like(whole, 255),
        "made/noise": rng.integers(0, 256, whole.shape, np.uint8),
        "made/dimmed": (whole * 0.6).astype(np.uint8),
        "made/shifted": np.roll(whole, 7, axis=1),
        "made/clipped right": whole[:, : width - 63].copy(),
        "made/clipped below": whole[: height - 40].copy(),
        "made/bgra": cv2.cvtColor(whole, cv2.COLOR_BGR2BGRA),
        "made/grey": cv2.cvtColor(whole, cv2.COLOR_BGR2GRAY),
        "made/empty": whole[:0].copy(),
    }
    return pictures


def sprites(side: Side) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(made-up face, plain face, window frame) as the side reads them."""
    tracker = side.tracker
    paths = (tracker.SPECIAL_PATH, tracker.PLAIN_PATH, tracker.FRAME_PATH)
    return tuple(tracker.load_sprite(path) for path in paths)


def finder_state(finder) -> object:
    """What a finder keeps between frames."""
    return plain((finder._recent, finder._last_t))


def reveal_state(reader) -> object:
    """What a reveal reader has added up, and what it says."""
    return None if reader is None else plain((reader.totals, reader.arrow, reader.frames, reader.slot()))


def picture_results(side: Side, window: np.ndarray) -> dict[str, object]:
    """Everything one side reads from one window crop."""
    tracker = side.tracker
    special, plain_face, frame = sprites(side)
    reader = tracker.RevealReader(special, plain_face)
    finder = tracker.MseaFinder()
    results = {
        "sprites": plain((special, plain_face, frame)),
        "buttons": outcome(lambda: tracker.buttons_active(window)),
        "buttons elsewhere": outcome(lambda: tracker.buttons_active(window, (100, 140))),
        "window": outcome(lambda: tracker.window_present(window, frame)),
        "nothing opaque": outcome(lambda: tracker.window_present(window, np.zeros_like(frame))),
        "no slots": outcome(lambda: reader.update(window, ())),
        "no slots, a bad strip": outcome(lambda: tracker.RevealReader(special, plain_face, (1, 2, 3)).update(window, ())),
        "nothing read": reveal_state(reader),
    }
    for turn in range(2):
        results[f"reveal {turn}"] = (outcome(lambda: reader.update(window, tracker.SLOT_CENTRES)), reveal_state(reader))
    results["reveal at the edge"] = (outcome(lambda: reader.update(window, (0, 164, 268, 440))), reveal_state(reader))
    # a stall between 1.10 and 2.0, no time after a time, times that go back a little and a lot
    for number, t in enumerate((None, 1.0, 1.05, 1.10, 2.0, 2.15, 2.151, None, 2.2, 2.1, 1.0)):
        results[f"figures {number}"] = (outcome(lambda t=t: finder.figures(window, t)), finder_state(finder))
    return results


def picture_differences(name: str, window: np.ndarray, legacy) -> list[str]:
    """Both sides on one window crop."""
    old, new = (picture_results(side, window) for side in sides(legacy))
    found: list[str] = []
    for key in old:
        _compare(f"{name} {key}", old[key], new[key], found)
    return found


def sequence_differences(windows: list[np.ndarray], times: list[float], legacy) -> list[str]:
    """Each side's network over different crops in a row: the frame stack holds three of them."""
    finders = [side.tracker.MseaFinder() for side in sides(legacy)]
    found: list[str] = []
    for number, (window, t) in enumerate(zip(windows, times, strict=True)):
        old, new = ((outcome(lambda f=f: f.figures(window, t)), finder_state(f)) for f in finders)
        _compare(f"sequence {number}", old, new, found)
    return found


def decode_differences(legacy, runs: int, seed: int) -> list[str]:
    """The heatmap's peaks on made network outputs, ties and thresholds among them."""
    rng = np.random.default_rng(seed)
    found: list[str] = []
    old, new = sides(legacy)
    for run in range(runs):
        maps = rng.normal(-3.0, 2.5, (4, 50, 110)).astype(np.float32)
        if run % 3 == 0:
            maps[0] = np.round(maps[0])  # equal peaks next to each other
        maps[3] *= 0.1
        if run % 5 == 0:
            maps[:, 10:12, 20:23] = (np.nan, np.inf, -np.inf)
            maps[1:, 30, :] = np.nan
        for min_p in (0.2, 0.6):
            results = [outcome(lambda side=side: side.tracker.decode(maps, min_p)) for side in (old, new)]
            _compare(f"decode {run} {min_p}", *results, found)
    return found


# --- shuffles ------------------------------------------------------------------------------------

Frames = list  # [(t, [(x, y, scale, score), ...]), ...]


def _tuples(frames) -> Frames:
    return [(t, [tuple(figure) for figure in figures]) for t, figures in frames]


def recorded_shuffles() -> dict[str, tuple[Frames, int, int]]:
    """The 18 real shuffles of the repository: name -> (frames, her slot before, after)."""
    out = {}
    for file in ("violetta_msea_shuffles.json", "violetta_two_moves.json"):
        for shuffle in json.loads((FIXTURES / file).read_text(encoding="utf-8"))["shuffles"]:
            out[shuffle["name"]] = (_tuples(shuffle["frames"]), shuffle["before"], shuffle["after"])
    return out


def _walks(rng, mapping, starts, lengths, sizes, seconds: float, begin: float = 0.0) -> Iterator[tuple[float, list]]:
    """(t, the four figures' true places) of one move: straight walks, each at its own depth."""
    centres = (60, 164, 268, 372)
    for t in np.arange(0.0, seconds, 1.0 / FPS):
        placed = []
        for figure, end in enumerate(mapping):
            way = float(np.clip((t - starts[figure]) / lengths[figure], 0.0, 1.0))
            walked = starts[figure] + lengths[figure]
            depth = float(np.clip((t - 0.2) / 0.6, 0, 1) - np.clip((t - walked) / 0.6, 0, 1))
            x = centres[figure] + (centres[end] - centres[figure]) * way
            placed.append((x, 168.0 + (sizes[figure] - 1.0) * 100 * depth, 1.0 + (sizes[figure] - 1.0) * depth))
        yield begin + float(t), placed


def _seen(rng, placed, drop: float, merge_px: float, false_rate: float) -> list:
    """What a detector would report: noise, figures missed, two close ones as one, figures that are not there."""
    figures = []
    for x, y, size in placed:
        near = any(abs(x - other[0]) < merge_px and abs(y - other[1]) < merge_px for other in figures)
        if near or rng.random() < drop:
            continue
        score = float(rng.uniform(0.1, 1.0))
        figures.append((x + float(rng.normal(0, 1.0)), y + float(rng.normal(0, 1.0)), size, score))
    while rng.random() < false_rate:
        figures.append((float(rng.uniform(10, 430)), float(rng.uniform(100, 250)), float(rng.uniform(0.3, 1.6)),
                        float(rng.uniform(0.1, 0.6))))
    rng.shuffle(figures)
    return [tuple(float(v) for v in figure) for figure in figures]


def made_shuffle(seed: int) -> Frames:
    """A made shuffle: of one move or two (every third), more or less spoilt."""
    rng = np.random.default_rng(seed)
    drop, merge_px = float(rng.choice([0.0, 0.1, 0.3, 0.5])), float(rng.choice([0.0, 15.0, 30.0]))
    false_rate = float(rng.choice([0.0, 0.1, 0.5]))
    two = seed % 3 == 0
    frames: Frames = []
    for number in range(2 if two else 1):
        starts = rng.uniform(0.5, 0.6, 4) if two else rng.uniform(0.9, 1.4, 4)
        lengths = rng.uniform(1.0, 1.2, 4) if two else rng.uniform(1.7, 2.7, 4)
        sizes = np.array([0.55, 1.35, 0.8, 1.1])[rng.permutation(4)]
        seconds = 2.4 if two else 4.8
        for t, placed in _walks(rng, rng.permutation(4), starts, lengths, sizes, seconds, number * seconds):
            frames.append((t, _seen(rng, placed, drop, merge_px, false_rate)))
    return frames


def odd_shuffles() -> dict[str, Frames]:
    """Figure frames at the edges: nothing, one frame, nobody, everybody still, times that repeat or go back."""
    clean = made_shuffle(1)
    still = [(k / FPS, [(float(x), 168.0, 1.0, 0.9) for x in (60, 164, 268, 372)]) for k in range(100)]
    rng = np.random.default_rng(5)
    crowded = [(t, figures + [(float(rng.uniform(20, 420)), float(rng.uniform(110, 240)),
                               float(rng.uniform(0.5, 1.4)), 0.3) for _ in range(3)]) for t, figures in clean]
    return {
        "no frames": [],
        "one frame": clean[:1],
        "two frames": clean[:2],
        "nobody": [(t, []) for t, _figures in clean],
        "still": still,
        "one figure": [(t, figures[:1]) for t, figures in clean],
        "a figure never seen": [(t, [f for f in figures if f[0] > 110]) for t, figures in clean],
        "times repeat and go back": clean[:40] + [clean[39], clean[20]] + clean[40:],
        "one time": [(1.0, figures) for _t, figures in clean],
        "a size of nothing": [(t, [(x, y, 0.0, s) for x, y, _z, s in figures]) for t, figures in clean],
        "crowded": crowded,  # over MAX_TRACKLETS
        "a gap": [frame for frame in clean if not 1.5 < frame[0] < 3.4],
        "whole numbers": [(k, [(60, 168, 1, 1), (164, 168, 1, 1)]) for k in range(6)],
    }


def shuffle_results(side: Side, frames: Frames) -> dict[str, object]:
    """Everything one side works out from one shuffle's figure frames."""
    fit, tracker = side.fit, side.tracker
    slots, rest_y = tracker.SLOT_CENTRES, tracker.REST_Y
    results = {
        "off slot": outcome(lambda: [tracker._off_slot(figures) for _t, figures in frames]) if side.name == "legacy"
        else outcome(lambda: [_new_off_slot(figures) for _t, figures in frames]),
        "motion": outcome(lambda: tracker._motion_only(frames)),
        "time order": outcome(lambda: fit._in_time_order(frames)),
        "tracklets": outcome(lambda: fit.build_tracklets(frames)),
        "rests": outcome(lambda: fit._rests_between_moves(fit._in_time_order(frames), slots)),
        "one move, short walks": outcome(lambda: fit.fit_shuffle(frames, slots, rest_y, fit.WALK_S_SPLIT)),
        "moves": outcome(lambda: fit.fit_moves(frames, slots, rest_y)),
        "from rest": outcome(lambda: tracker.track_from_rest(frames)),
        "two passes": outcome(lambda: tracker.pin_two_pass(frames)),
        "answer": outcome(lambda: tracker.pin_shuffle(frames)),
    }
    fits = []
    results["one move"] = outcome(lambda: fits.append(fit.fit_shuffle(frames, slots, rest_y)) or fits[0])
    whole = fits[0] if fits else None
    if whole is not None:
        results["observed"] = outcome(lambda: fit.observed(whole, frames))
        results["tracks"] = outcome(lambda: fit.tracks(whole, frames, slots, rest_y))
    return results


def _new_off_slot(figures) -> bool:
    from maple_solver.violetta.stage import off_slot

    return off_slot(figures)


def shuffle_differences(name: str, frames: Frames, legacy) -> list[str]:
    """Both sides on one shuffle."""
    old, new = (shuffle_results(side, frames) for side in sides(legacy))
    found: list[str] = []
    for key in sorted(old.keys() | new.keys()):
        _compare(f"{name} {key}", old.get(key), new.get(key), found)
    return found


# --- the tracker on scripts ----------------------------------------------------------------------


@dataclass
class Step:
    """One frame of a script: when, the figures seen, which window is shown."""

    t: float
    figures: list
    window: str  # "grey", "cyan", "gone"


@dataclass
class Script:
    """A run of the tracker: its frames, and what it knows at the start."""

    name: str
    steps: list[Step]
    start_slot: int | None = None
    reveal: bool = False
    frame_sprite: bool = True


class ScriptedFinder:
    """Gives the figures it is told to, in place of the network."""

    def __init__(self):
        self.figures_now: list = []
        self.asked: list[float | None] = []

    def figures(self, window, t=None):
        """The scripted figures; when it was asked is kept."""
        self.asked.append(t)
        return self.figures_now


def script_windows() -> dict[str, np.ndarray]:
    """The window as a script shows it: buttons grey, buttons cyan, gone."""
    grey = picture("violetta_reveal.png")
    return {"grey": grey, "cyan": picture("violetta_answer.png"), "gone": np.zeros_like(grey)}


def real_round_script() -> Script:
    """The Maple2 round of 2026-12-02: its figures and its answer windows, frame by frame."""
    data = json.loads((FIXTURES / "violetta_msea_round.json").read_text(encoding="utf-8"))
    steps = [Step(f["t"], [tuple(figure) for figure in f["figs"]], "cyan" if f["cyan"] else "grey")
             for f in data["frames"]]
    return Script("Maple2 2026-12-02", steps, start_slot=data["start_slot"] - 1)


def random_script(seed: int) -> Script:
    """A made round: one to three shuffles, answer windows between them, and what can go wrong."""
    rng = np.random.default_rng(1000 + seed)
    steps: list[Step] = []
    t = float(rng.uniform(0, 50))
    rest = [(float(x), 168.0, 1.0, 0.9) for x in (60, 164, 268, 372)]
    for _ in range(int(rng.integers(0, 30))):  # the reveal: nobody moves
        t += 1 / FPS
        steps.append(Step(t, rest, "grey"))
    for number in range(int(rng.integers(1, 4))):
        length = 1.0 if rng.random() < 0.15 else 10.0  # a shuffle cut short: under MIN_SHUFFLE_S
        base = t + (float(rng.uniform(4.0, 7.0)) if rng.random() < 0.2 else 0.04)  # a stall: maybe a missed turn
        two_moves = rng.random() < 0.4
        for at, figures in made_shuffle(int(rng.integers(0, 10_000)) * 3 + (0 if two_moves else 1)):
            if at > length:
                break
            t = base + at
            shown = str(rng.choice(["grey", "cyan", "gone"], p=[0.985, 0.005, 0.01]))
            steps.append(Step(t, figures, shown))
        for _ in range(int(rng.integers(1, 25))):  # the answer window, one frame long now and then
            t += 1 / FPS
            steps.append(Step(t, rest, "cyan"))
        for _ in range(int(rng.integers(1, 12)) if number else 3):
            t += 1 / FPS
            steps.append(Step(t, rest, "grey"))
    knows = rng.random() < 0.5
    start = int(rng.integers(0, 4)) if knows else None
    return Script(f"random {seed}", steps, start, reveal=bool(rng.random() < 0.7), frame_sprite=bool(rng.random() < 0.8))


def tracker_state(tracker) -> object:
    """Everything a tracker keeps between frames; the buffered frames as a digest.

    The digest is of their ``repr``: it tells floats to the bit and, with numpy 2, a numpy number from a plain one.
    """
    frames = hashlib.sha256(repr(tracker._frames).encode()).hexdigest()
    return plain((tracker.slot, tracker.turn, tracker.results, len(tracker._frames), frames, tracker._active, tracker._closed_t,
                  tracker._cyan_streak, tracker._moving_streak, tracker._reveal_open)), reveal_state(tracker.reveal)


def gave_a_turn(answer) -> bool:
    """True when an update's ANSWER (``outcome``) is a TurnResult: neither None nor something raised."""
    return answer[0] == "value" and answer[1] is not None


def _scripted_tracker(side: Side, script: Script):
    special, plain_face, frame = sprites(side)
    reveal = side.tracker.RevealReader(special, plain_face) if script.reveal else None
    finder = ScriptedFinder()
    return side.tracker.ViolettaTracker(finder, script.start_slot, reveal, frame if script.frame_sprite else None)


@dataclass
class Reached:
    """What the runs came to, counted on the legacy side: a comparison that reaches nothing proves nothing."""

    counts: Counter = field(default_factory=Counter)

    def update(self, answer: object, result) -> None:
        """Count one update's ANSWER (``outcome``) with the TurnResult it stands for, if any."""
        self.counts["updates"] += 1
        if result is None:
            return
        self.counts["turns"] += 1
        self.counts["turns with a slot" if result.slot is not None else "turns without a slot"] += 1
        lines = answer[2]
        self.counts["turns by the two passes"] += not any(" fit: " in line for line in lines)
        self.counts["turns after a missed one"] += any("a turn was missed" in line for line in lines)
        self.counts["turns of two moves"] += any("2 move(s)" in line for line in lines)


def script_differences(script: Script, legacy, reached: Reached | None = None) -> list[str]:
    """Both sides' trackers over one script."""
    windows = script_windows()
    trackers = [_scripted_tracker(side, script) for side in sides(legacy)]
    found: list[str] = []
    for number, step in enumerate(script.steps):
        answers = []
        for tracker in trackers:
            tracker.finder.figures_now = step.figures
            answer = outcome(lambda tracker=tracker: tracker.update(windows[step.window], step.t))
            answers.append((answer, tracker_state(tracker), len(tracker.finder.asked)))
        _compare(f"{script.name} frame {number}", *answers, found)
        if reached is not None:
            reached.update(answers[0][0], trackers[0].results[-1] if gave_a_turn(answers[0][0]) else None)
    return found


# --- recorded rounds -----------------------------------------------------------------------------


def recordings_folder() -> Path | None:
    """``bubut/datasets/raw_recordings`` beside this repository or its worktrees, None where there is none."""
    for parent in ROOT.parents:
        folder = parent / "bubut" / "datasets" / "raw_recordings"
        if folder.is_dir():
            return folder
    return None


def recorded_rounds() -> list[Path]:
    """Every recorded Violetta round: the folder with its ``frames.jsonl`` (read only, never written to)."""
    root = recordings_folder()
    if root is None:
        return []
    found = []
    for machine in MACHINES:
        for folder in sorted((root / machine).glob("*_violetta")):
            found += [place for place in (folder, folder / "burst") if (place / "frames.jsonl").is_file()][:1]
    return found


@dataclass
class RoundReport:
    """What a recorded round's comparison covered."""

    frames: int = 0  # window crops through both sides
    whole_windows: int = 0  # of them the ones both networks saw
    unreadable: int = 0
    figures: int = 0
    answers: list = field(default_factory=list)  # (slot, margin) per turn
    differences: list[str] = field(default_factory=list)


class _Kept:
    """A finder that remembers its last figures, so they can be compared at every frame."""

    def __init__(self, finder):
        self.finder = finder
        self.last: list | None = None

    def figures(self, window, t=None):
        self.last = self.finder.figures(window, t)
        return self.last


def solver_tracker(side: Side):
    """A tracker as the bot's solver makes it: the network, the reveal, the frame sprite."""
    special, plain_face, frame = sprites(side)
    tracker = side.tracker
    return tracker.ViolettaTracker(_Kept(tracker.MseaFinder()), reveal=tracker.RevealReader(special, plain_face),
                                   frame_sprite=frame)


def compare_window(trackers, window: np.ndarray, t: float, label: str, report: RoundReport) -> None:
    """One crop through both trackers (each with its own network), into REPORT."""
    answers = []
    for tracker in trackers:
        tracker.finder.last = None
        answer = outcome(lambda tracker=tracker: tracker.update(window, t))
        answers.append((answer, plain(tracker.finder.last), tracker_state(tracker)))
    _compare(label, *answers, report.differences)
    report.frames += 1
    seen = trackers[0].finder.last
    if seen is not None:
        report.whole_windows += 1
        report.figures += len(seen)
    if gave_a_turn(answers[0][0]):
        result = trackers[0].results[-1]
        report.answers.append((result.slot, round(result.margin, 3)))


def round_differences(folder: Path, legacy) -> RoundReport:
    """One recorded round's window crops, read one at a time, through both sides."""
    report = RoundReport()
    trackers = [solver_tracker(side) for side in sides(legacy)]
    with (folder / "frames.jsonl").open(encoding="utf-8") as index:
        for line in index:
            row = json.loads(line)
            if row.get("whole_screen"):
                continue
            window = cv2.imread(str(folder / row["file"]))
            if window is None:
                report.unreadable += 1
                continue
            compare_window(trackers, window, row["captured_at"], f"{folder.name} {row['file']}", report)
    return report


def answers_given_live(folder: Path) -> list[tuple[int | None, float]]:
    """(slot, margin) of every turn as the bot logged it in the round, [] without a log."""
    log = folder / "turns.jsonl"
    if not log.is_file():
        return []
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]
    return [(row["slot"], row["margin"]) for row in rows]
