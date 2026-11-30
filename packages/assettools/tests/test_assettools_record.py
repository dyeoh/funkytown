"""Screen recorder: privacy stand-ins, hourly files, retention."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_assettools.privacy import PinDialogGuard
from maple_assettools.record import FRAME_SIZE, SegmentWriter, prune, record, safe_frame, segment_path

PIN_TITLE = Path(__file__).parents[3] / "assets" / "pin" / "header.png"


def _game(value: int = 120) -> np.ndarray:
    rng = np.random.default_rng(value)
    return rng.integers(0, 255, (FRAME_SIZE[1], FRAME_SIZE[0], 3), dtype=np.uint8)


def test_private_states_and_pin_dialog_are_blanked() -> None:
    guard = PinDialogGuard.load(PIN_TITLE)
    game = _game()
    assert safe_frame("Enabled", game, guard) is game
    for state in ("Client Closed", "Patching", "Login", "CharacterSelect", "Client Launched"):
        assert safe_frame(state, game, guard).mean() < 30, state
    with_dialog = game.copy()
    title = cv2.imread(str(PIN_TITLE))  # BGR, like the frames
    assert title is not None
    with_dialog[207 : 207 + title.shape[0], 397 : 397 + title.shape[1]] = title
    assert safe_frame("Idle", with_dialog, guard).mean() < 30
    assert safe_frame("Enabled", None, guard).mean() < 30  # OFFLINE


def test_record_writes_hourly_files_and_keeps_going_offline(tmp_path: Path) -> None:
    times = iter([datetime(2026, 11, 29, 2, 59, 59), datetime(2026, 11, 29, 3, 0, 0), datetime(2026, 11, 29, 3, 0, 1)])
    replies: list[tuple[str, np.ndarray | None] | OSError] = [("Enabled", _game(1)), OSError("vm"), ("Idle", _game(2))]
    clock = [0.0]

    def fetch(_url: str) -> tuple[str, np.ndarray | None]:
        reply = replies.pop(0)
        if isinstance(reply, OSError):
            raise reply
        return reply

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    n = record(
        "http://vm",
        tmp_path,
        "Maple",
        fps=1,
        seconds=2.5,
        guard=PinDialogGuard(None),
        fetch=fetch,
        clock=lambda: clock[0],
        now=lambda: next(times),
        sleep=sleep,
        ffmpeg="",  # OpenCV path; the ffmpeg path is checked in test_ffmpeg_segment_plays
    )
    assert n == 3
    files = sorted(p.name for p in (tmp_path / "Maple").iterdir())
    assert files == ["Maple_20261129_0200.avi", "Maple_20261129_0300.avi"]
    reader = cv2.VideoCapture(str(tmp_path / "Maple" / files[1]))
    count = 0
    while reader.read()[0]:
        count += 1
    assert count == 2


def test_prune_drops_segments_past_retention(tmp_path: Path) -> None:
    for hour in (0, 10, 22):
        path = segment_path(tmp_path, "Maple", datetime(2026, 11, 28, hour))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    removed = prune(tmp_path, "Maple", datetime(2026, 11, 29, 3), keep_hours=12)
    assert [p.name for p in removed] == ["Maple_20261128_0000.avi", "Maple_20261128_1000.avi"]
    assert (tmp_path / "Maple" / "Maple_20261128_2200.avi").exists()


def test_ffmpeg_segment_plays(tmp_path: Path) -> None:
    import shutil

    import pytest

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg not installed")
    writer = SegmentWriter(tmp_path, "Maple", 10, ffmpeg=ffmpeg)
    when = datetime(2026, 11, 29, 3)
    for i in range(12):
        path = writer.write(_game(i), when)
    writer.close()
    assert path.suffix == ".mkv"
    reader = cv2.VideoCapture(str(path))
    count = 0
    while reader.read()[0]:
        count += 1
    assert count == 12


def test_slow_polling_repeats_frames_to_stay_real_time(tmp_path: Path) -> None:
    clock = [0.0]

    def fetch(_url: str) -> tuple[str, np.ndarray | None]:
        clock[0] += 0.25  # each poll takes 2.5 frame slots at 10 fps
        return "Enabled", _game(7)

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    n = record(
        "http://vm",
        tmp_path,
        "Maple",
        fps=10,
        seconds=3.0,
        guard=PinDialogGuard(None),
        fetch=fetch,
        clock=lambda: clock[0],
        now=lambda: datetime(2026, 11, 29, 3),
        sleep=sleep,
        ffmpeg="",
    )
    assert 29 <= n <= 33  # ~3 s of video at 10 fps despite only ~12 polls


def test_unknown_states_fail_closed() -> None:
    guard = PinDialogGuard(None)
    game = _game()
    for state in ("unknown", "", "Some New State", "offline"):
        assert safe_frame(state, game, guard).mean() < 30, state
    for state in ("Idle", "Enabled", "Ardent", "In Cash Shop", "Reviving", "Changing Channels"):
        assert safe_frame(state, game, guard) is game, state


def test_pin_dialog_is_found_on_a_scaled_frame() -> None:
    guard = PinDialogGuard.load(PIN_TITLE)
    with_dialog = _game()
    title = cv2.imread(str(PIN_TITLE))
    assert title is not None
    with_dialog[207 : 207 + title.shape[0], 397 : 397 + title.shape[1]] = title
    bigger = cv2.resize(with_dialog, (1920, 1080), interpolation=cv2.INTER_LINEAR)
    assert guard.shows_pin_dialog(bigger)


def test_a_state_change_during_the_poll_counts_as_private(monkeypatch: pytest.MonkeyPatch) -> None:
    from maple_assettools import record as record_module

    states = iter(["Idle", "Login"])  # disconnected between the frame and the second read
    monkeypatch.setattr(record_module, "fetch_state", lambda _url: next(states))
    monkeypatch.setattr(record_module, "fetch_frame", lambda _url: _game())
    state, _frame = record_module._fetch_live("http://vm")
    assert state == "Login"
