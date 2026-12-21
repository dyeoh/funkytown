"""Live check of R4 part 4: the Lie Detector's entry notice through the frozen legacy code and through maple_solver.

Run it on a test VM from the bot's folder (the bundle of ``scripts/vm/Build-LiveCheckBundle.ps1``),
with the game open and in the game world, either way:

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver/test_entry_notice_live.py -p no:xdist -s
    .venv\\Scripts\\python.exe -m tests.live.solver.entry_notice_check

It sends no input to the game and clicks nothing: the game's frames are only looked at. Two parts:

1. **Recorded pictures**, on this machine's Python and OpenCV: the comparisons of
   ``test_entry_notice_parity.py`` (every picture: the stroke picture, the match at every tilt,
   the text lines, the bars, the text check; the detector and the tracker over sequences of
   real frames; the legacy tests' scripted cases and seeded random runs), with the time each
   side takes to score a whole frame.
2. **The running game** for ``DURATION_S``: it opens its own capture of the game window (Windows
   Graphics Capture, next to the bot's) and takes one frame every ``SAMPLE_EVERY_S``. On each it
   compares both sides on the live frame (the results of one picture, upright and at one tilt of
   the round in turn, so that a frame is done in about a second on a VM) and on the live frame
   with a recorded notice put on it (so the positive has the game's own background), and feeds
   both to a detector of each side on the frames' own capture times. It times each side's
   ``score_frame`` and detector update per frame, and counts what the detectors confirmed on
   the live frames themselves (nothing is expected unless an entry notice shows) and on the
   pasted ones. The sampled frames are written as a frame folder that
   ``maple_vision.capture.replay`` reads.

Nothing here depends on legacy's waits: the detectors are timed by the frames' capture times,
so the check means the same at a VM's timing multiplier of 3.5 as at 1.0 (it is recorded in the
summary all the same).

It writes ``logs/live-solver-entry-notice-<time>/`` with ``summary.json`` (the numbers for the
pull request, plain numbers only) and prints the summary. ``differences`` must be empty. The run
keeps one core busy for about five minutes, at below normal priority from ``live_run.py``.

Files it needs besides the bot's own: ``tests/__init__.py``, ``tests/live/__init__.py``,
``tests/live/solver/``, ``tests/parity/__init__.py``, ``tests/parity/entry_notice_cases.py``,
``tests/parity/legacy_entry_notice_reference.py`` and ``tests/fixtures/lie_detector/``.
"""

from __future__ import annotations

import json
import platform
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from tests.parity import entry_notice_cases as cases
from tests.parity import legacy_entry_notice_reference as legacy

ROOT = Path(__file__).resolve().parents[3]
DURATION_S = 150.0
SAMPLE_EVERY_S = 1.0
FIRST_FRAME_S = 15.0  # the capture must deliver its first frame within this
FRAME_WAIT_S = 2.0
MIN_FRAMES = 40  # a run with fewer live frames than this measured too little
RANDOM_RUNS = 400
RANDOM_SEED = 7
PASTED = "starburst_green.jpg"  # a recorded upright notice, cut out with its blob ...
PASTED_BOX = (556, 106, 352, 324)  # ... x, y, w, h in that picture
PASTE_PLACES = ((120, 90), (500, 300), (900, 380), (300, 420))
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


def _sides():
    _old, new = cases.sides(legacy)
    return legacy, new.detection, new.text


def recorded() -> dict:
    """Part 1: every comparison of the parity tests on the recorded pictures, and the scripted runs."""
    _legacy, detection, _text = _sides()
    found: list[str] = []
    times: dict[str, list[float]] = {"legacy": [], "new": []}
    stills = cases.still_pictures()
    for number, (name, frame) in enumerate(stills.items()):
        found += cases.still_differences(name, frame, legacy)
        sides = [("legacy", legacy.score_frame), ("new", detection.score_frame)]
        if number % 2:
            sides.reverse()
        if frame.shape == (*cases.SCREEN, 3):
            for side, score in sides:
                times[side].append(_timed(score, frame)[1])
    runs = 0
    for name, frames, at in cases.real_detector_runs(legacy):
        found += cases.detector_differences(name, frames, at, legacy)
        runs += 1
    for name, tilt, seen_of, steps in cases.real_tracker_runs(legacy):
        found += cases.tracker_differences(name, tilt, seen_of, steps, legacy)
        runs += 1
    scripted = cases.legacy_test_runs(legacy) + cases.random_runs(legacy, RANDOM_RUNS, RANDOM_SEED)
    for run in scripted:
        found += cases.scripted_detector_differences(cases.detector_times(run), legacy)
    for run in cases.legacy_tracker_runs(legacy) + cases.random_runs(legacy, RANDOM_RUNS, RANDOM_SEED):
        found += cases.scripted_tracker_differences(run, legacy)
    return {
        "pictures": len(stills),
        "real_frame_runs": runs,
        "scripted_runs": len(scripted) * 2,
        "differences": found,
        "legacy_score_frame": _ms(times["legacy"][1:]),
        "new_score_frame": _ms(times["new"][1:]),
    }


class _LiveTotals:
    def __init__(self):
        self.frames = 0
        self.client_sizes: set[tuple[int, int]] = set()
        self.differences: list[str] = []
        self.confirmed_live = 0
        self.confirmed_pasted = 0
        self.pasted = 0
        self.times: dict[str, list[float]] = {name: [] for name in (
            "legacy_score_frame", "new_score_frame", "legacy_update", "new_update")}


class _Detectors:
    """A detector of each side on the live frames, and another pair on the frames with the notice put on."""

    def __init__(self):
        self.clock = cases.Clock()
        self.live = {"legacy": legacy.StarburstDetector(clock=self.clock),
                     "new": _sides()[1].StarburstDetector(clock=self.clock)}
        self.pasted = {"legacy": legacy.StarburstDetector(clock=self.clock),
                       "new": _sides()[1].StarburstDetector(clock=self.clock)}

    def update(self, which: dict, frame: np.ndarray, name: str, totals: _LiveTotals, *, timed: bool,
               legacy_first: bool) -> bool:
        order = ["legacy", "new"] if legacy_first else ["new", "legacy"]
        answers = {}
        for side in order:
            answer, took = _timed(which[side].update, frame)
            answers[side] = (cases.plain(answer), cases.detector_state(which[side]))
            if timed:
                totals.times[f"{side}_update"].append(took)
        if answers["legacy"] != answers["new"]:
            totals.differences.append(f"{name} detector: {answers['legacy']} / {answers['new']}")
        return bool(answers["legacy"][0])


def _pasted(frame: np.ndarray, number: int, notice: np.ndarray) -> np.ndarray:
    """FRAME with the recorded notice put on it at the NUMBERth place."""
    x, y = PASTE_PLACES[number % len(PASTE_PLACES)]
    height, width = notice.shape[:2]
    out = frame.copy()
    if y + height <= out.shape[0] and x + width <= out.shape[1]:
        out[y : y + height, x : x + width] = notice
    return out


def _compare_live(frame: np.ndarray, captured_s: float, detectors: _Detectors, notice: np.ndarray,
                  totals: _LiveTotals) -> None:
    """Both sides on one live frame and on it with the notice put on: every result, and the detectors."""
    _legacy, detection, _text = _sides()
    timed = totals.frames > 0
    first = totals.frames % 2 == 0
    sides = [("legacy", legacy.score_frame), ("new", detection.score_frame)]
    if not first:
        sides.reverse()
    for side, score in sides:
        took = _timed(score, frame)[1]
        if timed:
            totals.times[f"{side}_score_frame"].append(took)
    name = f"live {totals.frames}"
    tilts = (0.0, legacy.TILTS[totals.frames % len(legacy.TILTS)])  # every tilt in turn, a round in 12 frames
    totals.differences += cases.still_differences(name, frame, legacy, tilts=tilts)
    with_notice = _pasted(frame, totals.frames, notice)
    totals.differences += cases.still_differences(f"{name} + notice", with_notice, legacy, tilts=tilts)
    totals.pasted += 1
    detectors.clock.t = captured_s
    totals.confirmed_live += int(detectors.update(detectors.live, frame, name, totals, timed=timed,
                                                  legacy_first=first))
    totals.confirmed_pasted += int(detectors.update(detectors.pasted, with_notice, f"{name} + notice", totals,
                                                    timed=False, legacy_first=first))


def live(folder: Path, duration_s: float = DURATION_S) -> dict:
    """Part 2: both sides on frames of the running game, one a second for ``duration_s``."""
    from maple_core.timing import Deadline
    from maple_vision.capture.replay import FrameFolderWriter
    from maple_vision.capture.service import CaptureService
    from maple_vision.capture.wgc import open_game_window
    from maple_vision.frames import FrameBuffer

    x, y, w, h = PASTED_BOX
    notice = cases.picture(PASTED)[y : y + h, x : x + w].copy()
    detectors = _Detectors()
    buffer = FrameBuffer()
    service = CaptureService(open_game_window, buffer)
    totals = _LiveTotals()
    service.start()
    try:
        first = buffer.wait_newer(0, Deadline.after(FIRST_FRAME_S))
        if first is None:
            return {"error": "no frame from the game window: is the game open and not minimised?"}
        seq, next_at, ends_at = 0, 0.0, time.perf_counter() + duration_s
        with FrameFolderWriter(folder / "frames") as writer:
            while time.perf_counter() < ends_at:
                frame = buffer.wait_newer(seq, Deadline.after(FRAME_WAIT_S))
                if frame is None or time.perf_counter() < next_at:
                    seq = frame.seq if frame is not None else seq
                    continue
                seq, next_at = frame.seq, time.perf_counter() + SAMPLE_EVERY_S
                writer.add(frame)
                image = np.ascontiguousarray(frame.image)
                _compare_live(image, float(frame.captured_at), detectors, notice, totals)
                totals.frames += 1
                totals.client_sizes.add(frame.client_size)
    finally:
        service.stop()
    return {
        "frames": int(totals.frames),
        "client_sizes": sorted([int(v) for v in size] for size in totals.client_sizes),
        "differences": totals.differences,
        "confirmed_on_live_frames": int(totals.confirmed_live),
        "pasted": int(totals.pasted),
        "confirmed_with_the_notice_put_on": int(totals.confirmed_pasted),
        **{name: _ms(samples) for name, samples in totals.times.items()},
    }


def run_check(duration_s: float = DURATION_S) -> dict:
    """The whole check; the summary is written to logs/ and returned."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = ROOT / "logs" / f"live-solver-entry-notice-{stamp}"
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
    """The summary as JSON; a numpy number that got into it is written as the plain number it is (PR #83)."""
    return json.dumps(summary, indent=2, default=_plain_number)


def _plain_number(value: object) -> object:
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"{type(value).__name__} cannot be written to the summary")


def timing_multiplier() -> float:
    """The multiplier legacy's waits run at on this machine (1.0 on a development PC, 3.5 on a game VM)."""
    from src.common.timing import timing

    return float(timing.multiplier)


def passed(summary: dict) -> bool:
    """True when the live part ran on enough frames and the two sides never differed.

    Nothing in it depends on the machine's timing multiplier: the same verdict at 1.0 and at 3.5.
    """
    live_part = summary["live"]
    return "error" not in live_part and live_part["frames"] >= MIN_FRAMES and not summary["differences"]


def main() -> int:
    """Run the check, print the summary; exit code 0 only when it passed."""
    summary = run_check()
    print(summary_text(summary))
    return 0 if passed(summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
