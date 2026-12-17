"""Budget of the key path on the fake backend (docs/standards/performance.md)."""

from __future__ import annotations

import pytest
from maple_devtools.bench import budget_limit, micros_per_call
from maple_input.backend import FakeBackend
from maple_input.guard import KeyGuard
from maple_input.keys import resolve

pytestmark = pytest.mark.bench


def test_one_key_down_and_up_through_the_guard():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    key = resolve("a")

    def press() -> None:
        guard.down(key)
        guard.up(key)
        backend.events.clear()  # the fake's own record must not grow without bound

    assert micros_per_call(press) <= budget_limit("input.guard_overhead")
