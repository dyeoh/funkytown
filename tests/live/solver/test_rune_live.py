"""Live check of R4 rune on a test VM: see rune_check.py for what it does and how to run it.

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver -p no:xdist -s
"""

from __future__ import annotations

import json
import os

import pytest

from .rune_check import run_check

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MAPLE_LIVE") != "1", reason="a VM check: set MAPLE_LIVE=1"),
]


def test_the_rune_model_loads_and_legacy_and_new_agree_on_this_machine():
    summary = run_check()
    print(json.dumps(summary, indent=2))  # noqa: T201 (the numbers for the pull request)
    assert summary["load"]["legacy_available"], summary["load"]["legacy_problem"]
    assert summary["load"]["new_available"], summary["load"]["new_problem"]
    assert summary["load"]["sha256_matches_manifest"]
    assert summary["pictures"]["pytorch_answers_wrong"] == []
    assert summary["differences"] == []
