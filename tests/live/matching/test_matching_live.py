"""Live check of R3: the legacy matcher and maple_vision.matching on frames of the running game.

Run on a test VM with the game open and in the game world (the bot farming, or the
character standing on a map), from the bundle or checkout of this branch:

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/matching -p no:xdist -s

It opens its own capture of the game window (Windows Graphics Capture, next to the bot's),
sends no input, and for ``DURATION_S`` seconds takes one frame every ``SAMPLE_EVERY_S``.
On each frame it runs the per-frame checks of the legacy Notifier and location code (the
revive, unable-to-change-channel and end-chat region checks with their hashes, the town
quick-move button, and the watched templates over the whole frame) once with the frozen
legacy matcher and once through ``src/common/utils.py``, the adapter over
``maple_vision.matching``. The client's own scale is used, as the bot uses it.

It writes ``logs/live-matching-<time>/``: the sampled frames (a frame folder that
``maple_vision.capture.replay`` reads) and ``summary.json`` with the numbers for the pull
request: frames compared, the client sizes seen, differences (must be 0), hits, and the
time per frame of each side for all the checks together (median, 95th percentile and worst,
ms; the first frame left out). Those times are for this set of checks, which is larger than
what the bot runs per frame; what matters is legacy and new side by side. The run keeps one
core of the VM busy for five minutes.
"""

from __future__ import annotations

import json
import os
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
from maple_core.timing import Deadline
from maple_vision.capture.replay import FrameFolderWriter
from maple_vision.capture.service import CaptureService
from maple_vision.capture.wgc import open_game_window
from maple_vision.frames import Frame, FrameBuffer
from src.common import config, utils

from tests.parity import legacy_matching_reference as legacy
from tests.parity.matching_cases import client, compare_frame, frame_checks, watched_templates

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MAPLE_LIVE") != "1", reason="needs the game: set MAPLE_LIVE=1"),
]

ROOT = Path(__file__).resolve().parents[3]
DURATION_S = 300.0  # both sides take about 0.5 s a frame on the development PC: 1 to 2 s a sample
SAMPLE_EVERY_S = 1.0
FIRST_FRAME_S = 15.0  # the capture must deliver its first frame within this
FRAME_WAIT_S = 2.0
MIN_FRAMES = 60  # a run with fewer frames than this measured too little
REFERENCE_SIZE = (1366, 768)
PERCENTILE_95 = 0.95
MS = 1000.0


def _scale(frame: Frame) -> tuple[float, float]:
    width, height = frame.client_size
    return width / REFERENCE_SIZE[0], height / REFERENCE_SIZE[1]


def _ms(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)
    return {
        "median_ms": round(statistics.median(ordered) * MS, 3),
        "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * PERCENTILE_95))] * MS, 3),
        "max_ms": round(ordered[-1] * MS, 3),
    }


def _sample(buffer: FrameBuffer, writer: FrameFolderWriter, monkeypatch) -> dict:
    """Compare both sides on one frame a second until ``DURATION_S`` has passed.

    The client's scale is read from each frame, as the bot reads it from its window. Which side
    runs first alternates from frame to frame, and the first frame, which fills the caches, is
    left out of the timings.
    """
    checks = frame_checks(watched_templates())
    first = buffer.wait_newer(0, Deadline.after(FIRST_FRAME_S))
    assert first is not None, "no frame from the game window: is the game open and not minimised?"
    capture = client(_scale(first))
    monkeypatch.setattr(config, "capture", capture, raising=False)
    monkeypatch.setattr(legacy.config, "capture", capture)
    seq, next_at, ends_at = 0, 0.0, time.perf_counter() + DURATION_S
    totals = {"frames": 0, "hits": 0, "differences": [], "legacy_s": [], "new_s": [], "client_sizes": set()}
    while time.perf_counter() < ends_at:
        frame = buffer.wait_newer(seq, Deadline.after(FRAME_WAIT_S))
        if frame is None or time.perf_counter() < next_at:
            seq = frame.seq if frame is not None else seq
            continue
        seq, next_at = frame.seq, time.perf_counter() + SAMPLE_EVERY_S
        writer.add(frame)
        scale_x, scale_y = _scale(frame)
        capture.window.update(scale_x=scale_x, scale_y=scale_y)  # both sides share this window
        legacy_first = totals["frames"] % 2 == 0
        report = compare_frame(legacy, utils, np.asarray(frame.image), checks, legacy_first=legacy_first)
        if totals["frames"] > 0:
            totals["legacy_s"].append(report.legacy_s)
            totals["new_s"].append(report.new_s)
        totals["frames"] += 1
        totals["hits"] += report.hits
        totals["differences"] += [f"seq {frame.seq}: {difference}" for difference in report.differences]
        totals["client_sizes"].add(frame.client_size)
    return totals


def test_legacy_and_new_matching_agree_on_live_frames(monkeypatch):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = ROOT / "logs" / f"live-matching-{stamp}"
    buffer = FrameBuffer()
    service = CaptureService(open_game_window, buffer)
    service.start()
    try:
        with FrameFolderWriter(folder / "frames") as writer:
            totals = _sample(buffer, writer, monkeypatch)
    finally:
        service.stop()
    summary = {
        "frames": totals["frames"],
        "client_sizes": sorted(list(size) for size in totals["client_sizes"]),
        "differences": len(totals["differences"]),
        "first_differences": totals["differences"][:20],
        "hits": totals["hits"],
        "legacy_checks_per_frame": _ms(totals["legacy_s"]),
        "new_checks_per_frame": _ms(totals["new_s"]),
    }
    (folder / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))  # noqa: T201 (the numbers for the pull request)
    assert totals["frames"] >= MIN_FRAMES
    assert totals["differences"] == []
