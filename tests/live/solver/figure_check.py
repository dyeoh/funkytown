"""Live check of R4 part 6: the figure-tracking Lie Detector through the frozen legacy code and through maple_solver.

Run it on a test VM from the bot's folder (the bundle of ``scripts/vm/Build-LiveCheckBundle.ps1``),
with the game open and in the game world, either way:

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver/test_figure_live.py -p no:xdist -s
    .venv\\Scripts\\python.exe -m tests.live.solver.figure_check

It sends no input to the game and never moves the mouse: the game's frames are only looked at. Two parts:

1. **Recorded pictures and rounds**, on this machine's Python and OpenCV: the comparisons of
   ``test_figure_parity.py`` (every figure picture, the shapes at every angle, the small parts, the
   recorded and made countdowns, the bundled recorded frames and ``SCRIPTS`` through both trackers,
   the filter taking over among them), and how long each side takes for one update of either
   tracker and for one countdown frame of the lock, side by side in turn.
2. **The running game** for ``DURATION_S``: it opens its own capture of the game window (Windows
   Graphics Capture, next to the bot's) and takes a frame every ``SAMPLE_EVERY_S``. Both sides look
   at the live frame alone, cut where the window would be: a lock finder, the standby test and a
   tracker of each kind that is told a shape waits there (what they find means nothing; they must
   find the same). And at the live frame with a recorded figure window put on it, one recorded
   picture a frame, in the recording's own time: the standby window, a countdown until the lock, then
   the bundled round through both trackers, again and again. The first two seconds' frames and then
   one in ``KEEP_EVERY`` are written as a frame folder that ``maple_vision.capture.replay`` reads.

It writes ``logs/live-solver-figure-<time>/`` with ``summary.json`` (the numbers for the pull
request, plain numbers only) and prints the summary. ``differences`` must be empty.

Files it needs besides the bot's own: ``tests/__init__.py``, ``tests/live/__init__.py``,
``tests/live/solver/``, ``tests/parity/__init__.py``, ``tests/parity/figure_cases.py``,
``tests/parity/legacy_figure_reference/`` and ``tests/fixtures/lie_detector/``.
"""

from __future__ import annotations

import json
import platform
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from tests.parity import figure_cases as cases

ROOT = Path(__file__).resolve().parents[3]
DURATION_S = 150.0
SAMPLE_EVERY_S = 0.1
FIRST_FRAME_S = 15.0  # the capture must deliver its first frame within this
FRAME_WAIT_S = 2.0
MIN_FRAMES = 80  # a run with fewer live frames than this measured too little: one recorded round takes some 70
PART_SEEDS = range(4)
SCRIPTS = ("across a decoy", "chevron under START", "very long steps", "leaps away", "breaks while it waits",
           "breaks after the launch")
WINDOW_AT = (299, 85)  # where the game opened its window in the recorded rounds, client px
PLAY_IN_WINDOW = (5, 25)
STANDBY_FRAMES = 3
PACES = {1: "every_frame", 2: "every_second_frame"}
ALONE_FRAMES = 60  # the trackers on the live frame alone start over after this many
KEEP_FIRST_S = 2.0
KEEP_EVERY = 20
EXPECTED_WITHIN_PX = 0.01
PERCENTILE_95 = 0.95
MS = 1000.0


def _ms(samples: list[float]) -> dict[str, float] | None:
    if not samples:
        return None
    ordered = sorted(samples)
    return {
        "median_ms": round(statistics.median(ordered) * MS, 2),
        "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * PERCENTILE_95))] * MS, 2),
        "max_ms": round(ordered[-1] * MS, 2),
    }


def _timed(function, *args):
    started = time.perf_counter()
    result = function(*args)
    return result, time.perf_counter() - started


def clip_lock(clip) -> tuple[tuple[float, float], np.ndarray, float]:
    """The bundled round's lock-on."""
    return tuple(float(v) for v in clip["lock"]), clip["mask"].astype(bool), float(clip["t0"])


def update_times(rounds: int = 1) -> dict[str, dict | None]:
    """How long each side takes for one new field of the bundled round and one countdown frame, in turn.

    A tracker gets the frames before its own as the solver hands them over (``RecentFrames``). Once every
    frame is solved, and once every second one: only then is there a frame it skipped to measure motion against.
    """
    clip, countdown = np.load(cases.BENCH_CLIP), cases.countdowns()["maple_2012"]
    frames = [(play, float(t)) for play, t in zip(clip["frames"], clip["times"], strict=True)]
    taken: dict[str, list[float]] = {}
    for _ in range(rounds):
        for kind, every in ((kind, every) for kind in cases.KINDS for every in PACES):
            trackers = {side.name: side.choice.make_tracker(*clip_lock(clip), kind) for side in cases.sides()}
            for number in range(0, len(frames), every):
                earlier = frames[max(0, number - cases.RECENT) : number]
                for name, tracker in trackers.items():
                    fields, was_launched = tracker.fields, tracker.launched
                    took = _timed(tracker.update, *frames[number], earlier)[1]
                    if was_launched and tracker.fields != fields:
                        taken.setdefault(f"{name}_{kind}_update_{PACES[every]}", []).append(took)
        finders = {side.name: side.lock.LockFinder() for side in cases.sides()}
        for play, t in countdown:
            for name, finder in finders.items():
                taken.setdefault(f"{name}_lock_frame", []).append(_timed(finder.update, play, t)[1])
    return {name: _ms(samples) for name, samples in taken.items()}


def recorded() -> dict:
    """Part 1: the comparisons of the parity tests, on this machine."""
    found: list[str] = []
    reached = cases.Reached()
    pictures = cases.play_pictures()
    for name, play in pictures.items():
        found += cases.picture_differences(name, play)
    clip = np.load(cases.BENCH_CLIP)["frames"]
    for name, shape in cases.SHAPES.items():
        found += cases.shape_differences(name, cases.shape_mask(shape, 300, 200, 20), clip[20], clip[18])
    for seed in PART_SEEDS:
        found += cases.part_differences(seed)
    countdowns = cases.countdowns() | cases.made_countdowns()
    with reached.watching(cases.sides()[0]):
        for name, frames in countdowns.items():
            found += cases.lock_differences(name, frames, reached)
    matches = [cases.bench_clip_match(kind, every) for kind in cases.KINDS for every in (1, 4)]
    for name in SCRIPTS:
        kinds = cases.KINDS if cases.SCRIPTS[name].breaks_at is None else ("paths",)
        matches += [cases.script_differences(name, cases.SCRIPTS[name], kind, reached) for kind in kinds]
    for match in matches:
        found += match.differences
    old, new = cases.take_over_lines(5)
    if old != new or [line for lines in new for line in lines] != [cases.TAKE_OVER_LINE]:
        found.append(f"the take-over line: {old} / {new}"[:600])
    found += [f"unreadable frame, {name}: {old} / {new}"[:600] for name, old, new in cases.unreadable_answers() if old != new]
    return {
        "pictures": len(pictures),
        "countdowns": len(countdowns),
        "tracker_runs": len(matches),
        "tracker_updates": sum(match.updates for match in matches),
        "reached": {name: int(count) for name, count in sorted(reached.counts.items())},
        "differences": found,
        **update_times(),
    }


def too_small(image: np.ndarray) -> str | None:
    """Why the recorded window cannot be put on a client of this size, None when it fits."""
    wide, high = WINDOW_AT[0] + cases.WINDOW[0], WINDOW_AT[1] + cases.WINDOW[1]
    if image.shape[1] >= wide and image.shape[0] >= high:
        return None
    return f"the game's client is {image.shape[1]}x{image.shape[0]}: this check needs at least {wide}x{high}"


class PutOnRound:
    """The recorded figure window put on the live frames: standby, a countdown, the bundled round; then again."""

    def __init__(self):
        self.sides = cases.sides()
        self.clip = np.load(cases.BENCH_CLIP)
        self.clip_frames, self.clip_times = self.clip["frames"], [float(t) for t in self.clip["times"]]
        countdown = cases.countdowns()["maple_2012"]  # its first pictures are the smaller standby window's
        self.countdown = [(play, t) for play, t in countdown if play.shape[:2] == (cases.H, cases.W)]
        self.standby = cases.picture("figure_standby_window.png")
        self.differences: list[str] = []
        self.counts: Counter = Counter()
        self.farthest_px = 0.0
        self._begin()

    def _begin(self) -> None:
        self.number = 0
        self.finders = [side.lock.LockFinder() for side in self.sides]
        self.matches = [cases.Match("put on", kind, clip_lock(self.clip), self.sides) for kind in cases.KINDS]
        self.earlier: list[tuple[np.ndarray, float]] = []

    def look(self, frame: np.ndarray) -> None:
        """The next recorded picture, put on ``frame``, through both sides."""
        number, self.number = self.number, self.number + 1
        if number < STANDBY_FRAMES:
            self._standby(frame.copy())
        elif number < STANDBY_FRAMES + len(self.countdown):
            self._countdown(frame.copy(), *self.countdown[number - STANDBY_FRAMES])
        else:
            self._round(frame.copy(), number - STANDBY_FRAMES - len(self.countdown))

    def _put_on(self, image: np.ndarray, play: np.ndarray) -> np.ndarray:
        """``play`` where the window's play area is on ``image``; the play area cut out again, as the solver does.

        A copy: a view would keep the whole frame in memory for as long as it is an earlier frame.
        """
        x, y = WINDOW_AT[0] + PLAY_IN_WINDOW[0], WINDOW_AT[1] + PLAY_IN_WINDOW[1]
        place = np.s_[y : y + cases.H, x : x + cases.W]
        image[place] = play
        return image[place].copy()

    def _standby(self, image: np.ndarray) -> None:
        x, y = WINDOW_AT
        high, wide = self.standby.shape[:2]
        image[y : y + high, x : x + wide] = self.standby
        rect = (x + 20, y + 20, 448, 396)  # the fixture holds the window with 20 px around it
        answers = [cases.outcome(lambda s=side: s.lock.is_standby(image, rect)) for side in self.sides]
        self._same("standby", answers)
        self.counts["standby_windows_seen"] += answers[1][1] is True

    def _countdown(self, image: np.ndarray, play: np.ndarray, t: float) -> None:
        crop = self._put_on(image, play)
        answers = [(cases.outcome(lambda f=finder: f.update(crop, t)), cases.lock_state(finder)) for finder in self.finders]
        self._same(f"countdown {t}", answers)
        self.counts["countdown_frames_with_a_lock"] += cases.gave_something(answers[1][0])

    def _round(self, image: np.ndarray, index: int) -> None:
        crop, t = self._put_on(image, self.clip_frames[index]), self.clip_times[index]
        for match in self.matches:
            match.update(crop, t, self.earlier)
        got = next(match for match in self.matches if match.kind == "filter").trackers[1].out  # the clip holds its points
        self.farthest_px = max(self.farthest_px, float(np.abs(np.array(got) - self.clip["expected"][index]).max()))
        self.earlier = [*self.earlier, (crop, t)][-cases.RECENT :]
        if index + 1 == len(self.clip_times):
            self._end()

    def _end(self) -> None:
        for match in self.matches:
            self.differences += match.differences
        self.counts["rounds_played"] += 1
        self._begin()

    def _same(self, label: str, answers: list) -> None:
        if answers[0] != answers[1]:
            self.differences.append(f"put on, {label}: {answers[0]} / {answers[1]}"[:600])


class LiveFigure:
    """Both sides on the live frames, alone and with the recorded window put on them."""

    def __init__(self):
        self.sides = cases.sides()
        self.put_on = PutOnRound()
        self.finders = [side.lock.LockFinder() for side in self.sides]
        self.matches: list[cases.Match] = []
        self.earlier: list[tuple[np.ndarray, float]] = []
        self.differences: list[str] = []
        self.frames = self.updates = self.locks = 0
        self.compare_s: list[float] = []

    def look(self, frame: np.ndarray, captured_s: float) -> None:
        """One live frame through everything."""
        started = time.perf_counter()
        with cases.steady_magnitude():
            self._alone(frame, captured_s)
            self.put_on.look(frame)
        self.frames += 1
        self.compare_s.append(time.perf_counter() - started)

    def _alone(self, frame: np.ndarray, captured_s: float) -> None:
        x, y = WINDOW_AT[0] + PLAY_IN_WINDOW[0], WINDOW_AT[1] + PLAY_IN_WINDOW[1]
        crop = frame[y : y + cases.H, x : x + cases.W].copy()
        rect = (*WINDOW_AT, *cases.WINDOW)
        answers = []
        for side, finder in zip(self.sides, self.finders, strict=True):
            answers.append((cases.outcome(lambda f=finder: f.update(crop, captured_s)), cases.lock_state(finder),
                            cases.outcome(lambda s=side: s.lock.is_standby(frame, rect))))
        if answers[0] != answers[1]:
            self.differences.append(f"live {self.frames}: {answers[0]} / {answers[1]}"[:600])
        self.locks += cases.gave_something(answers[1][0])
        if self.frames % ALONE_FRAMES == 0:
            self._start_over(captured_s)
        for match in self.matches:
            match.update(crop, captured_s, self.earlier)
        self.updates += len(self.matches)
        self.earlier = [*self.earlier, (crop, captured_s)][-cases.RECENT :]

    def _start_over(self, captured_s: float) -> None:
        self._collect()
        mask = cases.shape_mask(cases.SHAPES["triangle"], 379, 254)
        lock = (cases.centre_of(mask), mask, captured_s)
        self.matches = [cases.Match(f"live {self.frames}", kind, lock, self.sides) for kind in cases.KINDS]

    def _collect(self) -> None:
        for match in self.matches:
            self.differences += match.differences
        self.matches = []

    def summary(self) -> dict:
        """The live part's numbers."""
        self._collect()
        unfinished = [text for match in self.put_on.matches for text in match.differences]
        return {
            "frames": int(self.frames),
            "differences": self.differences + self.put_on.differences + unfinished,
            "tracker_updates_on_live_frames": int(self.updates),
            "locks_on_live_frames": int(self.locks),
            "standby_windows_seen": int(self.put_on.counts["standby_windows_seen"]),
            "countdown_frames_with_a_lock": int(self.put_on.counts["countdown_frames_with_a_lock"]),
            "rounds_with_a_window_put_on": int(self.put_on.counts["rounds_played"]),
            "farthest_from_the_recorded_points_px": round(self.put_on.farthest_px, 4),
            "one_frame_of_every_comparison": _ms(self.compare_s[1:]),
        }


def live(folder: Path, duration_s: float = DURATION_S) -> dict:
    """Part 2: both sides on frames of the running game for ``duration_s``."""
    from maple_core.timing import Deadline
    from maple_vision.capture.replay import FrameFolderWriter
    from maple_vision.capture.service import CaptureService
    from maple_vision.capture.wgc import open_game_window
    from maple_vision.frames import FrameBuffer

    figure = LiveFigure()
    buffer = FrameBuffer()
    service = CaptureService(open_game_window, buffer)
    client_sizes: set[tuple[int, int]] = set()
    service.start()
    try:
        first = buffer.wait_newer(0, Deadline.after(FIRST_FRAME_S))
        if first is None:
            return {"error": "no frame from the game window: is the game open and not minimised?"}
        small = too_small(first.image)
        if small is not None:
            return {"error": small}
        ended_early = None
        began_s = float(first.captured_at)
        seq, next_at, ends_at = 0, 0.0, time.perf_counter() + duration_s
        with FrameFolderWriter(folder / "frames") as writer:
            while time.perf_counter() < ends_at:
                frame = buffer.wait_newer(seq, Deadline.after(FRAME_WAIT_S))
                if frame is None or time.perf_counter() < next_at:
                    seq = frame.seq if frame is not None else seq
                    continue
                ended_early = too_small(frame.image)
                if ended_early is not None:  # somebody made the window smaller: what was seen until now counts
                    break
                seq, next_at = frame.seq, time.perf_counter() + SAMPLE_EVERY_S
                captured_s = float(frame.captured_at)
                if captured_s - began_s < KEEP_FIRST_S or figure.frames % KEEP_EVERY == 0:
                    writer.add(frame)
                figure.look(np.ascontiguousarray(frame.image), captured_s)
                client_sizes.add(frame.client_size)
    finally:
        service.stop()
    return {**figure.summary(), "ended_early": ended_early, "client_sizes": sorted([int(v) for v in size] for size in client_sizes)}


def run_check(duration_s: float = DURATION_S) -> dict:
    """The whole check; the summary is written to logs/ and returned. OpenCV works on one thread, as in a round."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = ROOT / "logs" / f"live-solver-figure-{stamp}"
    folder.mkdir(parents=True, exist_ok=True)
    summary: dict = {
        "machine": platform.node(),
        "python": platform.python_version(),
        "opencv": cv2.__version__,
        "numpy": np.__version__,
        "timing_multiplier": timing_multiplier(),
    }
    threads = cv2.getNumThreads()
    cv2.setNumThreads(1)
    try:
        summary["recorded"] = recorded()
        summary["live"] = live(folder, duration_s)
    finally:
        cv2.setNumThreads(threads)
    summary["differences"] = summary["recorded"]["differences"] + summary["live"].get("differences", [])
    (folder / "summary.json").write_text(summary_text(summary), encoding="utf-8")
    return summary


def summary_text(summary: dict) -> str:
    """The summary as JSON; a numpy number that got into it is written as the plain number it is (PR #83).

    Not-a-number and infinity are refused (``allow_nan``): JSON has neither.
    """
    return json.dumps(summary, indent=2, default=_plain_number, allow_nan=False)


def _plain_number(value: object) -> object:
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"{type(value).__name__} cannot be written to the summary")


def timing_multiplier() -> float:
    """The multiplier legacy's waits run at on this machine (1.0 on a development PC, 3.5 on a game VM)."""
    from src.common.timing import timing

    return float(timing.multiplier)


def passed(summary: dict) -> bool:
    """True when both sides never differed and the live part saw enough.

    Enough: ``MIN_FRAMES`` live frames, and with the window put on them the standby window told, the
    countdown locked and one whole recorded round played with the points the clip holds. Locks on the
    live frames alone are only reported: anything white and still may be there. So is a run that ended early
    because the window was made smaller: it passes when it had seen enough by then. Nothing in it depends on
    the machine's timing multiplier or speed.
    """
    live_part = summary["live"]
    if "error" in live_part or summary["differences"]:
        return False
    needed = ("standby_windows_seen", "countdown_frames_with_a_lock", "rounds_with_a_window_put_on")
    if any(live_part[name] == 0 for name in needed):
        return False
    return live_part["frames"] >= MIN_FRAMES and live_part["farthest_from_the_recorded_points_px"] <= EXPECTED_WITHIN_PX


def main() -> int:
    """Run the check, print the summary; exit code 0 only when it passed."""
    summary = run_check()
    print(summary_text(summary))
    return 0 if passed(summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
