"""Live check of R4 part 4 (the entry notice) on a test VM: see entry_notice_check.py for what it does.

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver/test_entry_notice_live.py -p no:xdist -s
"""

from __future__ import annotations

import os

import pytest

from .entry_notice_check import passed, run_check, summary_text

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MAPLE_LIVE") != "1", reason="needs the game: set MAPLE_LIVE=1"),
]


def test_the_entry_notice_agrees_on_recorded_pictures_and_on_the_running_game():
    summary = run_check()
    print(summary_text(summary))  # noqa: T201 (the numbers for the pull request)
    assert "error" not in summary["live"], summary["live"]
    assert summary["differences"] == []
    assert passed(summary)
