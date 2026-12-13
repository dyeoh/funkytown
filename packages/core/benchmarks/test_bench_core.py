"""Budgets of the core primitives every hot path uses (docs/standards/performance.md)."""

from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest
from maple_core.bus import EventBus
from maple_core.logging import configure_logging, get_logger
from maple_core.timing import AbortToken, Deadline
from maple_devtools.bench import budget_limit, micros_per_call

pytestmark = pytest.mark.bench


@pytest.fixture
def info_level_logging() -> Iterator[None]:
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    configure_logging("INFO")
    yield
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])


def test_bus_publish():
    bus = EventBus()
    seen: list[int] = []
    bus.subscribe(int, seen.append)
    bus.subscribe_queue(int)

    assert micros_per_call(lambda: bus.publish(1)) <= budget_limit("core.bus.publish")


@pytest.mark.usefixtures("info_level_logging")
def test_filtered_debug_call():
    log = get_logger("maple.bench")

    def call() -> None:
        log.debug("bench.frame_scored", score=0.93, frame_seq=7)

    assert micros_per_call(call) <= budget_limit("core.logging.filtered_debug")


def test_deadline_and_abort_check():
    deadline = Deadline.after(60.0)
    abort = AbortToken()

    def poll() -> bool:
        return deadline.expired or abort.fired

    assert micros_per_call(poll) <= budget_limit("core.timing.deadline_check")
