"""Live check of R4 part 5: the Violetta Lie Detector through the frozen legacy code and through maple_solver.

Run it on a test VM from the bot's folder (the bundle of ``scripts/vm/Build-LiveCheckBundle.ps1``),
with the game open and in the game world, either way:

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver/test_violetta_live.py -p no:xdist -s
    .venv\\Scripts\\python.exe -m tests.live.solver.violetta_check

It sends no input to the game and clicks nothing: the game's frames are only looked at. Two parts:

1. **Recorded pictures and shuffles**, on this machine's Python and OpenCV: the comparisons of
   ``test_violetta_parity.py`` (every Violetta picture through the buttons, the frame sprite, the
   reveal and the network; the 18 real shuffles, made and odd ones through both fits; the recorded
   Maple2 round and made rounds through both trackers), with the time each side takes for one
   frame of the network and for one shuffle. The recorded shuffles must also end where the game
   had her.
2. **The running game** for ``DURATION_S``: it opens its own capture of the game window (Windows
   Graphics Capture, next to the bot's) and takes a frame every ``SAMPLE_EVERY_S``. Two trackers of
   each side look at it, as the bot's solver makes them: one pair at the live frame alone, cut
   where the window would be (no window is there: the frame sprite must say so), one pair at the
   live frame with a recorded Violetta window put on it, on the frames' own capture times. The
   put-on window goes through ``SHOWN``: the reveal, the shuffle, the answer window, again and
   again, so the reveal is read, the network runs next to the farming bot and the answer window
   opens. On the live frame alone the network and the reveal are compared too, on whatever the game
   shows there. The first two seconds' frames and then one in ``KEEP_EVERY`` are written as a frame
   folder that ``maple_vision.capture.replay`` reads.

Nothing here depends on legacy's waits: the trackers are timed by the frames' capture times, so
the check means the same at a VM's timing multiplier of 3.5 as at 1.0 (it is recorded in the
summary all the same).

It writes ``logs/live-solver-violetta-<time>/`` with ``summary.json`` (the numbers for the pull
request, plain numbers only) and prints the summary. ``differences`` must be empty.

Files it needs besides the bot's own: ``tests/__init__.py``, ``tests/live/__init__.py``,
``tests/live/solver/``, ``tests/parity/__init__.py``, ``tests/parity/violetta_cases.py``,
``tests/parity/legacy_violetta_reference.py`` and ``tests/fixtures/lie_detector/``.
"""

from __future__ import annotations

import contextlib
import io
import json
import platform
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from tests.parity import legacy_violetta_reference as legacy
from tests.parity import violetta_cases as cases

ROOT = Path(__file__).resolve().parents[3]
DURATION_S = 90.0
SAMPLE_EVERY_S = 0.1  # the network takes frames up to 0.15 s apart as one stretch
FIRST_FRAME_S = 15.0  # the capture must deliver its first frame within this
FRAME_WAIT_S = 2.0
MIN_FRAMES = 100  # a run with fewer live frames than this measured too little
MADE_SHUFFLES = 12
MADE_ROUNDS = 8
DECODE_RUNS = 30
SEED = 7
WINDOW_AT = (462, 225)  # where the window is cut from and put on the client: about its middle
# One turn as it is put on the live frames: (recorded window, for this many seconds of capture time).
SHOWN = (("violetta_reveal.png", 1.5), ("violetta_shuffle.png", 3.5), ("violetta_answer.png", 2.0))
KEEP_FIRST_S = 2.0
KEEP_EVERY = 20
TIMED_ROUNDS = 10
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


def _recorded_times(shuffles) -> dict[str, dict | None]:
    """How long each side takes for one frame of the network and for one recorded shuffle."""
    times: dict[str, list[float]] = {}
    window = cases.picture("violetta_msea_answer_0.png")
    for side in cases.sides(legacy):
        finder = side.tracker.MseaFinder()
        finder.figures(window)  # the first forward sets the network up
        times[f"{side.name}_network_frame"] = [_timed(finder.figures, window)[1] for _ in range(TIMED_ROUNDS)]
        with contextlib.redirect_stdout(io.StringIO()):  # the [Violetta] lines
            times[f"{side.name}_shuffle"] = [
                _timed(side.tracker.pin_shuffle, frames)[1] for frames, _before, _after in shuffles.values()
            ]
    return {name: _ms(samples) for name, samples in times.items()}


def recorded() -> dict:
    """Part 1: the comparisons of the parity tests, on this machine."""
    found: list[str] = []
    pictures = cases.window_pictures()
    for name, window in pictures.items():
        found += cases.picture_differences(name, window, legacy)
    found += cases.decode_differences(legacy, DECODE_RUNS, SEED)
    shuffles = cases.recorded_shuffles()
    wrong = []
    new = cases.sides(legacy)[1].tracker
    for name, (frames, before, after) in shuffles.items():
        found += cases.shuffle_differences(name, frames, legacy)
        if new.pin_shuffle(frames)[0][before] != after:
            wrong.append(name)
    odd = cases.odd_shuffles()
    made = {f"made {seed}": cases.made_shuffle(seed) for seed in range(MADE_SHUFFLES)}
    for name, frames in (odd | made).items():
        found += cases.shuffle_differences(name, frames, legacy)
    reached = cases.Reached()
    scripts = [cases.real_round_script(), *(cases.random_script(seed) for seed in range(MADE_ROUNDS))]
    for script in scripts:
        found += cases.script_differences(script, legacy, reached)
    return {
        "pictures": len(pictures),
        "recorded_shuffles": len(shuffles),
        "recorded_shuffles_answered_wrong": wrong,
        "made_and_odd_shuffles": len(odd) + len(made),
        "scripted_rounds": len(scripts),
        "scripted": {name: int(count) for name, count in sorted(reached.counts.items())},
        "differences": found,
        **_recorded_times(shuffles),
    }


def shown_start_slot() -> int:
    """The slot the made-up Violetta stands in on the reveal that is put on (the simulator's own record)."""
    return int(json.loads((cases.FIXTURES / "violetta_meta.json").read_text(encoding="utf-8"))["target"])


def too_small(image: np.ndarray) -> str | None:
    """Why the recorded window cannot be put on a client of this size, None when it fits."""
    window = cases.picture(SHOWN[0][0])
    wide, high = WINDOW_AT[0] + window.shape[1], WINDOW_AT[1] + window.shape[0]
    if image.shape[1] >= wide and image.shape[0] >= high:
        return None
    return f"the game's client is {image.shape[1]}x{image.shape[0]}: this check needs at least {wide}x{high}"


class LiveTrackers:
    """Two trackers of each side on the live frames, and two on them with a recorded window put on."""

    def __init__(self):
        sides = cases.sides(legacy)
        self.live = [cases.solver_tracker(side) for side in sides]
        self.pasted = [cases.solver_tracker(side) for side in sides]
        self.finders = [side.tracker.MseaFinder() for side in sides]
        self.readers = [side.tracker.RevealReader(*cases.sprites(side)[:2]) for side in sides]
        self.centres = sides[0].tracker.SLOT_CENTRES
        self.windows = {name: cases.picture(name) for name, _seconds in SHOWN}
        self.live_report = cases.RoundReport()
        self.pasted_report = cases.RoundReport()
        self.differences: list[str] = []
        self.frames = 0
        self.did_not_fit = 0
        self.compare_s: list[float] = []

    def shown_at(self, elapsed_s: float) -> np.ndarray:
        """The recorded window put on at ELAPSED_S of capture time."""
        left = elapsed_s % sum(seconds for _name, seconds in SHOWN)
        for name, seconds in SHOWN:
            if left < seconds:
                return self.windows[name]
            left -= seconds
        return self.windows[SHOWN[-1][0]]

    def look(self, frame: np.ndarray, captured_s: float, elapsed_s: float) -> None:
        """Both sides on one live frame, alone and with the window put on it."""
        started = time.perf_counter()
        name = f"live {self.frames}"
        self.frames += 1
        window = self.shown_at(elapsed_s)
        height, width = window.shape[:2]
        x, y = WINDOW_AT
        if y + height > frame.shape[0] or x + width > frame.shape[1]:
            self.did_not_fit += 1  # a small client
            return
        place = np.s_[y : y + height, x : x + width]
        alone = np.ascontiguousarray(frame[place])
        cases.compare_window(self.live, alone, captured_s, name, self.live_report)
        self._compare_what_is_there(alone, captured_s, name)
        with_window = frame.copy()
        with_window[place] = window
        cases.compare_window(self.pasted, with_window[place], captured_s, f"{name} + window", self.pasted_report)
        self.compare_s.append(time.perf_counter() - started)

    def _compare_what_is_there(self, crop: np.ndarray, captured_s: float, name: str) -> None:
        """The network and the reveal on the game's own picture, which the trackers do not look at."""
        figures = [cases.outcome(lambda f=f: f.figures(crop, captured_s)) for f in self.finders]
        reveals = []
        for reader in self.readers:
            reveals.append((cases.outcome(lambda r=reader: r.update(crop, self.centres)), cases.reveal_state(reader)))
        if figures[0] != figures[1]:
            self.differences.append(f"{name} figures: {figures[0]} / {figures[1]}")
        if reveals[0] != reveals[1]:
            self.differences.append(f"{name} reveal: {reveals[0]} / {reveals[1]}")

    def summary(self) -> dict:
        """The live part's numbers."""
        differences = self.differences + self.live_report.differences + self.pasted_report.differences
        return {
            "frames": int(self.frames),
            "differences": differences,
            "windows_seen_on_live_frames": int(self.live_report.whole_windows),
            "windows_seen_with_one_put_on": int(self.pasted_report.whole_windows),
            "window_did_not_fit": int(self.did_not_fit),
            "figures_with_a_window_put_on": int(self.pasted_report.figures),
            "turns_with_a_window_put_on": len(self.pasted_report.answers),
            "start_slot_read": self.pasted[1].reveal.slot(),
            "start_slot_shown": shown_start_slot(),
            "one_frame_of_every_comparison": _ms(self.compare_s[1:]),
        }


def live(folder: Path, duration_s: float = DURATION_S) -> dict:
    """Part 2: both sides on frames of the running game for ``duration_s``."""
    from maple_core.timing import Deadline
    from maple_vision.capture.replay import FrameFolderWriter
    from maple_vision.capture.service import CaptureService
    from maple_vision.capture.wgc import open_game_window
    from maple_vision.frames import FrameBuffer

    trackers = LiveTrackers()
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
        began_s = float(first.captured_at)
        seq, next_at, ends_at = 0, 0.0, time.perf_counter() + duration_s
        with FrameFolderWriter(folder / "frames") as writer:
            while time.perf_counter() < ends_at:
                frame = buffer.wait_newer(seq, Deadline.after(FRAME_WAIT_S))
                if frame is None or time.perf_counter() < next_at:
                    seq = frame.seq if frame is not None else seq
                    continue
                seq, next_at = frame.seq, time.perf_counter() + SAMPLE_EVERY_S
                captured_s = float(frame.captured_at)
                if captured_s - began_s < KEEP_FIRST_S or trackers.frames % KEEP_EVERY == 0:
                    writer.add(frame)
                trackers.look(np.ascontiguousarray(frame.image), captured_s, captured_s - began_s)
                client_sizes.add(frame.client_size)
    finally:
        service.stop()
    return {**trackers.summary(), "client_sizes": sorted([int(v) for v in size] for size in client_sizes)}


def run_check(duration_s: float = DURATION_S) -> dict:
    """The whole check; the summary is written to logs/ and returned."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = ROOT / "logs" / f"live-solver-violetta-{stamp}"
    folder.mkdir(parents=True, exist_ok=True)
    summary: dict = {
        "machine": platform.node(),
        "python": platform.python_version(),
        "opencv": cv2.__version__,
        "numpy": np.__version__,
        "timing_multiplier": timing_multiplier(),
    }
    summary["recorded"] = recorded()
    summary["live"] = live(folder, duration_s)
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
    """True when both sides never differed, the recorded shuffles came out right and the live part saw enough.

    Enough: ``MIN_FRAMES`` live frames, and on the window put on them figures found, the start slot
    read as the picture shows it and at least one turn answered. Windows seen on the live frames alone
    are only reported: a real round may be on screen. Nothing in it depends on the machine's timing multiplier: the same verdict at 1.0 and at 3.5.
    """
    live_part = summary["live"]
    if "error" in live_part or summary["differences"] or summary["recorded"]["recorded_shuffles_answered_wrong"]:
        return False
    if live_part["figures_with_a_window_put_on"] == 0 or live_part["turns_with_a_window_put_on"] == 0:
        return False
    return live_part["frames"] >= MIN_FRAMES and live_part["start_slot_read"] == live_part["start_slot_shown"]


def main() -> int:
    """Run the check, print the summary; exit code 0 only when it passed."""
    summary = run_check()
    print(summary_text(summary))
    return 0 if passed(summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
