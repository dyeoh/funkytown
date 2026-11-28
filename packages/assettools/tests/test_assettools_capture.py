"""Live frame capture: keep state changes and scene changes, skip near-duplicates."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from maple_assettools.capture import FrameSampler, capture, frame_name


def _frame(level: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    noise = rng.integers(0, 4, (90, 160, 3), dtype=np.uint8)
    return np.full((90, 160, 3), level, np.uint8) + noise


def test_sampler_keeps_first_state_change_and_scene_change() -> None:
    sampler = FrameSampler()
    assert sampler.keep("Enabled", _frame(100))
    assert not sampler.keep("Enabled", _frame(100, seed=1))  # same screen, animation noise
    assert sampler.keep("Ardent", _frame(100, seed=2))  # state change
    assert sampler.keep("Ardent", _frame(200))  # different screen


def test_frame_name_is_filesystem_safe() -> None:
    when = datetime(2026, 11, 28, 9, 5, 7, tzinfo=UTC)
    assert frame_name("maple2", "Client Launched", when) == "maple2_client-launched_20261128T090507.jpg"
    assert frame_name("maple", "???", when) == "maple_unknown_20261128T090507.jpg"


def test_capture_saves_kept_frames_and_survives_fetch_errors(tmp_path: Path) -> None:
    replies: list[tuple[str, np.ndarray | None] | OSError] = [
        ("Client Closed", _frame(240)),  # desktop / bot GUI: never saved
        ("Login", _frame(50)),
        OSError("bot restarting"),
        ("Login", _frame(50, seed=3)),  # duplicate
        ("CharacterSelect", _frame(150)),
        ("CharacterSelect", None),  # undecodable screenshot
    ]
    now = [0.0]

    def fetch(_url: str) -> tuple[str, np.ndarray | None]:
        reply = replies.pop(0)
        if isinstance(reply, OSError):
            raise reply
        return reply

    def sleep(seconds: float) -> None:
        now[0] += seconds

    saved = capture(
        "http://vm", tmp_path, "maple", seconds=5, interval=1, fetch=fetch, clock=lambda: now[0], sleep=sleep
    )
    assert [p.name.split("_")[1] for p in saved] == ["login", "characterselect"]
    assert all(p.exists() for p in saved)
