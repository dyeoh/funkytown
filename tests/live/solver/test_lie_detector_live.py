"""Live check of R4 part 3 (the text Lie Detector) on a test VM: see lie_detector_check.py for what it does.

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver/test_lie_detector_live.py -p no:xdist -s
"""

from __future__ import annotations

import json
import os

import pytest

from .lie_detector_check import MIN_FRAMES, run_check, scenarios_as_written

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MAPLE_LIVE") != "1", reason="needs the game: set MAPLE_LIVE=1"),
]


def test_the_lie_detector_agrees_on_recorded_pictures_and_on_the_running_game():
    summary = run_check()
    print(json.dumps(summary, indent=2))  # noqa: T201 (the numbers for the pull request)
    assert scenarios_as_written(summary), summary["recorded"]["scenario_misses"]
    assert "error" not in summary["live"], summary["live"]
    assert summary["live"]["frames"] >= MIN_FRAMES
    assert summary["differences"] == []
