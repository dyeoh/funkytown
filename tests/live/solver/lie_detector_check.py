"""Live check of R4 part 3: the text Lie Detector through the frozen legacy code and through maple_solver.

Run it on a test VM from the bot's folder (the bundle of ``scripts/vm/Build-LiveCheckBundle.ps1``),
with the game open and in the game world, either way:

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver/test_lie_detector_live.py -p no:xdist -s
    .venv\\Scripts\\python.exe -m tests.live.solver.lie_detector_check

It sends no input to the game: the solves it compares are played against the simulated game of
``tests/parity/lie_detector_cases`` (its input driver is a stand-in), and the game's own frames
are only looked at. Two parts:

1. **Recorded pictures**, on this machine's Python and OpenCV: the comparisons of
   ``test_lie_detector_parity.py`` (the panel on the recorded panels and on pictures that are not
   one, the confirming detector, the pass notice in the whole frame and in regions, the keys and
   the answer typed with each value of the setting), and every scenario of the simulated game,
   with the time each side takes to find a panel in a whole frame.
2. **The running game** for ``DURATION_S``: it opens its own capture of the game window (Windows
   Graphics Capture, next to the bot's) and takes one frame every ``SAMPLE_EVERY_S``. On each it
   compares both sides: the panel search, the pass notice in the whole frame and in the middle of
   the client, and the same with a recorded panel and the recorded notice put on the live frame
   (so the positives have the game's own background). It times each side's panel search and
   notice search per frame and counts panels and notices found on the live frames themselves
   (none is expected unless a Lie Detector shows). The sampled frames are written as a frame
   folder that ``maple_vision.capture.replay`` reads.

It writes ``logs/live-solver-lie-detector-<time>/`` with ``summary.json`` (the numbers for the
pull request) and prints the summary. ``differences`` must be empty. Importing the bot's
controller loads its captcha reader (about 400 MB, as in the bot); the run keeps one core busy
for about five minutes, at below normal priority from ``live_run.py``.

Files it needs besides the bot's own: ``tests/__init__.py``, ``tests/live/__init__.py``,
``tests/live/solver/``, ``tests/parity/__init__.py``, ``tests/parity/lie_detector_cases.py``,
``tests/parity/legacy_lie_detector_reference.py``, ``tests/parity/legacy_captcha_reference.py``,
``tests/fixtures/lie_detector/`` and ``tests/fixtures/meso_cap/``.
"""

from __future__ import annotations

import importlib
import json
import platform
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from tests.parity import legacy_lie_detector_reference as legacy
from tests.parity import lie_detector_cases as cases

ROOT = Path(__file__).resolve().parents[3]
DURATION_S = 150.0
SAMPLE_EVERY_S = 1.0
FIRST_FRAME_S = 15.0  # the capture must deliver its first frame within this
FRAME_WAIT_S = 2.0
MIN_FRAMES = 60  # a run with fewer live frames than this measured too little
MIDDLE = (341, 192, 1024, 576)  # the middle of a 1366x768 client: the minigame watch's region
PASTED_PANEL = ("panel_58s.jpg", (380, 290))
PASTED_TALL = ("panel_tall_cursor_2.png", (352, 395))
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


def _modules():
    detection = importlib.import_module("src.detection.lie_detector")
    controller = importlib.import_module("src.game.lie_detector")
    return detection, controller


def recorded(workdir: Path) -> dict:
    """Part 1: every comparison of the parity tests on the recorded pictures, and every simulated solve."""
    from src.common import templates
    from src.common.local_settings import local_settings
    from src.detection.captcha_solver import Reading

    detection, controller = _modules()
    found: list[str] = []
    times: dict[str, list[float]] = {"legacy": [], "new": []}
    frames = cases.detection_frames()
    for number, (name, frame) in enumerate(frames.items()):
        found += cases.panel_differences(name, frame, legacy, detection)
        sides = [("legacy", legacy.find_panel), ("new", detection.find_panel)]
        if number % 2:
            sides.reverse()
        for side, find in sides:
            times[side].append(_timed(find, frame)[1])
    sequence = list(cases.panel_frames().values())[:12] + list(cases.not_panel_frames().values())[:4]
    found += cases.detector_differences("sequence", sequence, legacy, detection)
    notices = {**cases.notice_frames(ok_sprite=templates.LIE_DETECTOR_OK_SPRITES[0]), **cases.covered_notice_frames()}
    for name, frame in notices.items():
        found += cases.notice_differences(name, frame, legacy, controller)
    found += cases.key_differences(legacy, controller)
    found += cases.answer_differences(legacy, controller, Reading, local_settings)
    flows = _flows(controller, workdir)
    return {
        "panel_frames": len(frames),
        "notice_frames": len(notices),
        "scenarios": flows["scenarios"],
        "scenario_misses": flows["misses"],
        "differences": found + flows["differences"],
        "legacy_find_panel": _ms(times["legacy"][1:]),
        "new_find_panel": _ms(times["new"][1:]),
        "legacy_solve_s": flows["legacy_s"],
        "new_solve_s": flows["new_s"],
    }


def _flows(controller, workdir: Path) -> dict:
    """Every scenario of the simulated game, legacy and new; the wall time of each side's solves."""
    reader = controller.lie_detector_solver._reader
    found, misses, took = [], [], {"legacy": 0.0, "new": 0.0}
    for scenario in cases.SCENARIOS:
        first = cases.first_panel(scenario, legacy.find_panel)
        old, legacy_s = _timed(
            lambda scenario=scenario, first=first: cases.run_side(
                legacy, scenario, first, workdir / scenario.name / "legacy", real_reader=reader
            )
        )
        new, new_s = _timed(
            lambda scenario=scenario, first=first: cases.run_side(
                controller, scenario, first, workdir / scenario.name / "new", real_reader=reader
            )
        )
        took["legacy"] += legacy_s
        took["new"] += new_s
        found += cases.flow_differences(scenario.name, old, new)
        misses += cases.scenario_misses(scenario, old)
    return {"scenarios": len(cases.SCENARIOS), "differences": found, "misses": misses,
            "legacy_s": round(took["legacy"], 1), "new_s": round(took["new"], 1)}


class _LiveTotals:
    def __init__(self):
        self.frames = 0
        self.client_sizes: set[tuple[int, int]] = set()
        self.differences: list[str] = []
        self.panels_seen = 0
        self.notices_seen = 0
        # what was pasted onto live frames and not found, by both sides alike: no difference, still worth knowing
        self.pasted_panels = 0
        self.pasted_panels_missed = 0
        self.pasted_notices = 0
        self.pasted_notices_missed = 0
        self.times: dict[str, list[float]] = {name: [] for name in (
            "legacy_find_panel", "new_find_panel", "legacy_notice_whole", "new_notice_whole",
            "legacy_notice_middle", "new_notice_middle")}


def _compare_live(frame: np.ndarray, detection, controller, totals: _LiveTotals, *, legacy_first: bool) -> None:
    """Both sides on one live frame, alone and with the recorded panel and notice put on it."""
    timed = totals.frames > 0
    sides = [("legacy", legacy.find_panel, legacy._find_pass_notice),
             ("new", detection.find_panel, controller._find_pass_notice)]
    if not legacy_first:
        sides.reverse()
    results = {}
    for side, find_panel, find_notice in sides:
        panel, panel_s = _timed(find_panel, frame)
        whole, whole_s = _timed(find_notice, frame, None)
        middle, middle_s = _timed(find_notice, frame, MIDDLE)
        results[side] = (panel, whole, middle)
        if timed:
            totals.times[f"{side}_find_panel"].append(panel_s)
            totals.times[f"{side}_notice_whole"].append(whole_s)
            totals.times[f"{side}_notice_middle"].append(middle_s)
    if results["legacy"] != results["new"]:
        totals.differences.append(f"frame {totals.frames}: {results['legacy']} / {results['new']}")
    # the panel score is a numpy number, so the comparison is a numpy bool: counted as a plain int
    totals.panels_seen += int(results["legacy"][0][0] >= legacy.DETECT_THRESHOLD)
    totals.notices_seen += int(results["legacy"][1] is not None)
    name = f"live {totals.frames}"
    for crop, at in (PASTED_PANEL, PASTED_TALL):
        dx, dy = cases.PANELS[crop]
        pasted = cases.paste(frame, cases.picture(crop), (at[0] - dx, at[1] - dy))
        totals.differences += cases.panel_differences(f"{name} + {crop}", pasted, legacy, detection)
        totals.pasted_panels += 1
        totals.pasted_panels_missed += int(detection.find_panel(pasted)[0] < legacy.DETECT_THRESHOLD)
    with_notice = cases.paste(frame, cases.picture("passed_notice_real.png"), cases.NOTICE_AT)
    totals.differences += cases.notice_differences(f"{name} + notice", with_notice, legacy, controller,
                                                   regions=(None, MIDDLE))
    totals.pasted_notices += 1
    totals.pasted_notices_missed += int(controller._find_pass_notice(with_notice, None) is None)


def live(folder: Path, duration_s: float = DURATION_S) -> dict:
    """Part 2: both sides on frames of the running game, one a second for ``duration_s``."""
    from maple_core.timing import Deadline
    from maple_vision.capture.replay import FrameFolderWriter
    from maple_vision.capture.service import CaptureService
    from maple_vision.capture.wgc import open_game_window
    from maple_vision.frames import FrameBuffer

    detection, controller = _modules()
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
                _compare_live(image, detection, controller, totals, legacy_first=totals.frames % 2 == 0)
                totals.frames += 1
                totals.client_sizes.add(frame.client_size)
    finally:
        service.stop()
    return {
        "frames": totals.frames,
        "client_sizes": sorted(list(size) for size in totals.client_sizes),
        "differences": totals.differences,
        "panels_seen_on_live_frames": totals.panels_seen,
        "notices_seen_on_live_frames": totals.notices_seen,
        "pasted_panels": totals.pasted_panels,
        "pasted_panels_missed": totals.pasted_panels_missed,
        "pasted_notices": totals.pasted_notices,
        "pasted_notices_missed": totals.pasted_notices_missed,
        **{name: _ms(samples) for name, samples in totals.times.items()},
    }


def run_check(duration_s: float = DURATION_S) -> dict:
    """The whole check; the summary is written to logs/ and returned."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = ROOT / "logs" / f"live-solver-lie-detector-{stamp}"
    folder.mkdir(parents=True, exist_ok=True)
    summary: dict = {
        "machine": platform.node(),
        "python": platform.python_version(),
        "opencv": cv2.__version__,
        "numpy": np.__version__,
    }
    summary["timing_multiplier"] = timing_multiplier()
    summary["recorded"] = recorded(folder / "flows")
    summary["live"] = live(folder, duration_s)
    summary["differences"] = summary["recorded"]["differences"] + summary["live"].get("differences", [])
    (folder / "summary.json").write_text(summary_text(summary), encoding="utf-8")
    return summary


def summary_text(summary: dict) -> str:
    """The summary as JSON; a numpy number that got into it is written as the plain number it is.

    Maple2, 2026-12-21: the check ran for five minutes and then failed here on one numpy count,
    so nothing of it reached the status page.
    """
    return json.dumps(summary, indent=2, default=_plain_number)


def _plain_number(value: object) -> object:
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"{type(value).__name__} cannot be written to the summary")


def timing_multiplier() -> float:
    """The multiplier legacy's waits run at on this machine (1.0 on a development PC, 3.5 on a game VM)."""
    from src.common.timing import timing

    return float(timing.multiplier)


def scenarios_as_written(summary: dict) -> bool:
    """True when the scenarios' own expectations hold here: they are written for waits at 1.0.

    A scenario names what it tests (``four_wrong``: four wrong answers fill the minute). With a
    game VM's longer waits the simulated minute runs out sooner (Maple2, 2026-12-21: the fourth
    reading got 9 frames and the solver gave up, on both sides alike), so there a scenario that
    ends otherwise is recorded in the summary and does not fail the check. Both sides still have
    to do the same: that is ``differences``.
    """
    return summary["timing_multiplier"] != 1.0 or not summary["recorded"]["scenario_misses"]


def passed(summary: dict) -> bool:
    """True when nothing differs, the scenarios ended as meant (above) and enough live frames were compared."""
    live_part = summary["live"]
    return (
        not summary["differences"]
        and scenarios_as_written(summary)
        and "error" not in live_part
        and live_part["frames"] >= MIN_FRAMES
    )


def main() -> int:
    """Run the check and print the summary; exit code 0 only when it passed."""
    summary = run_check()
    print(json.dumps(summary, indent=2))
    return 0 if passed(summary) else 1


if __name__ == "__main__":
    sys.exit(main())
