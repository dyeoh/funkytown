"""Live check of R4 part 6 (the figure-tracking Lie Detector) on a test VM: see figure_check.py for what it does.

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver/test_figure_live.py -p no:xdist -s
"""

from __future__ import annotations

import os

import pytest

from .figure_check import passed, run_check, summary_text

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MAPLE_LIVE") != "1", reason="needs the game: set MAPLE_LIVE=1"),
]


def test_the_figure_trackers_agree_on_recorded_rounds_and_on_the_running_game():
    summary = run_check()
    print(summary_text(summary))  # noqa: T201 (the numbers for the pull request)
    assert "error" not in summary["live"], summary["live"]
    assert summary["differences"] == []
    assert passed(summary)
