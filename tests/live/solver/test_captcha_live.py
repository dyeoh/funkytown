"""Live check of R4 captcha on a test VM: see captcha_check.py for what it does and how to run it.

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver -p no:xdist -s
"""

from __future__ import annotations

import json
import os

import pytest

from .captcha_check import run_check

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MAPLE_LIVE") != "1", reason="a VM check: set MAPLE_LIVE=1"),
]


def test_the_captcha_reader_loads_and_legacy_and_new_agree_on_this_machine():
    summary = run_check()
    print(json.dumps(summary, indent=2))  # noqa: T201 (the numbers for the pull request)
    assert summary["load"]["legacy_available"], summary["load"]["legacy_printed"]
    assert summary["load"]["new_available"], summary["load"]["new_printed"]
    assert summary["load"]["sha256_matches_manifest"]
    assert summary["runs"]["recorded_answers_wrong"] == []
    assert summary["differences"] == []
