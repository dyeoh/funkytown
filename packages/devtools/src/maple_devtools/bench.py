"""Helpers for benchmarks: the budget a measurement must stay under, and a steady way to measure.

A benchmark lives in ``packages/<name>/benchmarks/test_bench_<name>.py``, is
marked ``bench`` and asserts ``micros_per_call(...) <= budget_limit("<budget>")``.
"""

from __future__ import annotations

import timeit
from collections.abc import Callable
from pathlib import Path

from .checks.budgets import BUDGETS, load

MICROS_PER_SECOND = 1_000_000
DEFAULT_CALLS = 2000
DEFAULT_ROUNDS = 7


def repository_root(start: Path | None = None) -> Path:
    """The nearest folder at or above ``start`` (default: this file) that holds the budget file."""
    here = (start or Path(__file__)).resolve()
    for folder in (here, *here.parents):
        if (folder / BUDGETS).is_file():
            return folder
    raise FileNotFoundError(BUDGETS)


def budget_limit(name: str, root: Path | None = None) -> float:
    """The limit of budget ``name``, in the budget's own unit."""
    for budget in load(root or repository_root()):
        if budget.name == name:
            return budget.limit
    raise KeyError(name)


def micros_per_call(
    function: Callable[[], object], *, calls: int = DEFAULT_CALLS, rounds: int = DEFAULT_ROUNDS
) -> float:
    """Microseconds per call of ``function``: the fastest of ``rounds`` runs of ``calls`` calls.

    The fastest round is the one least disturbed by other work on the machine,
    which is what makes a budget assertion steady on a shared CI runner.
    """
    best = min(timeit.repeat(function, number=calls, repeat=rounds))
    return best / calls * MICROS_PER_SECOND
