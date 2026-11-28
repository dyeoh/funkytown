"""Live-frame verification: masked WZ sprite vs legacy crop on the same frame."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_assettools.catalog import Entry, Status
from maple_assettools.live import Match, Verdict, best_match, containment, parity_failures, verdict, verify_live

FRAME_W, FRAME_H = 320, 200
SPRITE_AT = (120, 70)


def _sprite_bgra() -> np.ndarray:
    """A 24x16 button-ish sprite: textured body, transparent rounded corners."""
    rng = np.random.default_rng(7)
    sprite = np.zeros((16, 24, 4), np.uint8)
    sprite[..., :3] = rng.integers(40, 220, (16, 24, 3), dtype=np.uint8)
    sprite[..., 3] = 255
    for y, x in ((0, 0), (0, 23), (15, 0), (15, 23)):
        sprite[y, x, 3] = 0
    return sprite


def _frame_with(sprite: np.ndarray | None) -> np.ndarray:
    rng = np.random.default_rng(1)
    frame = rng.integers(0, 60, (FRAME_H, FRAME_W, 3), dtype=np.uint8)
    if sprite is not None:
        x, y = SPRITE_AT
        h, w = sprite.shape[:2]
        alpha = sprite[..., 3:4].astype(np.float32) / 255.0
        region = frame[y : y + h, x : x + w].astype(np.float32)
        frame[y : y + h, x : x + w] = (sprite[..., :3] * alpha + region * (1 - alpha)).astype(np.uint8)
    return frame


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, Entry]:
    """Repo root with one WZ sprite (assets/game/<id>.png) and its legacy crop."""
    sprite = _sprite_bgra()
    (tmp_path / "assets" / "game").mkdir(parents=True)
    cv2.imwrite(str(tmp_path / "assets" / "game" / "ui.buttons.ok.png"), sprite)
    (tmp_path / "assets" / "ui" / "buttons").mkdir(parents=True)
    legacy_crop = _frame_with(sprite)[SPRITE_AT[1] : SPRITE_AT[1] + 16, SPRITE_AT[0] : SPRITE_AT[0] + 24]
    cv2.imwrite(str(tmp_path / "assets" / "ui" / "buttons" / "ok.png"), legacy_crop)
    entry = Entry(id="ui.buttons.ok", legacy="assets/ui/buttons/ok.png", status=Status.WZ, wz_path="UI/x")
    return tmp_path, entry


def test_best_match_finds_masked_sprite() -> None:
    sprite = _sprite_bgra()
    mask = np.where(sprite[..., 3] > 0, 255, 0).astype(np.uint8)
    match = best_match(_frame_with(sprite), np.ascontiguousarray(sprite[..., :3]), mask)
    assert match is not None
    assert (match.x, match.y) == SPRITE_AT
    assert match.score > 0.95


def test_best_match_skips_template_larger_than_frame() -> None:
    assert best_match(np.zeros((10, 10, 3), np.uint8), np.zeros((20, 20, 3), np.uint8)) is None


@pytest.mark.parametrize(
    ("wz", "legacy", "expected"),
    [
        (Match(0.95, 10, 10, 20, 20), Match(0.97, 11, 9, 20, 20), Verdict.CONFIRMED),
        # padded WZ sprite around a tighter legacy crop (live menu_icon case)
        (Match(0.96, 551, 725, 30, 30), Match(0.99, 553, 730, 28, 22), Verdict.CONFIRMED),
        (Match(0.95, 90, 10, 20, 20), Match(0.97, 10, 10, 20, 20), Verdict.WZ_MISS),
        (Match(0.50, 10, 10, 20, 20), Match(0.97, 10, 10, 20, 20), Verdict.WZ_MISS),
        (None, Match(0.97, 10, 10, 20, 20), Verdict.WZ_MISS),
        (Match(0.95, 10, 10, 20, 20), Match(0.40, 10, 10, 20, 20), Verdict.WZ_ONLY),
        (Match(0.30, 10, 10, 20, 20), None, Verdict.ABSENT),
    ],
)
def test_verdict(wz: Match | None, legacy: Match | None, expected: Verdict) -> None:
    assert verdict(wz, legacy) is expected


def test_verify_live_confirms_and_picks_deciding_frame(repo: tuple[Path, Entry]) -> None:
    root, entry = repo
    frames = {"empty.png": _frame_with(None), "button.png": _frame_with(_sprite_bgra())}
    [result] = verify_live([entry], frames, root / "assets", root)
    assert result.verdict is Verdict.CONFIRMED
    assert result.frame == "button.png"


def test_verify_live_absent_and_skips_legacy_only_entries(repo: tuple[Path, Entry]) -> None:
    root, entry = repo
    legacy_only = Entry(id="x.y", legacy="assets/x/y.png", status=Status.LEGACY_SCREENSHOT)
    results = verify_live([entry, legacy_only], {"empty.png": _frame_with(None)}, root / "assets", root)
    assert [r.id for r in results] == ["ui.buttons.ok"]
    assert results[0].verdict is Verdict.ABSENT


def test_counts_tally_every_frame_and_pass_parity(repo: tuple[Path, Entry]) -> None:
    root, entry = repo
    frames = {"a.png": _frame_with(None), "b.png": _frame_with(_sprite_bgra()), "c.png": _frame_with(_sprite_bgra())}
    [result] = verify_live([entry], frames, root / "assets", root)
    assert (result.counts.confirmed, result.counts.absent) == (2, 1)
    assert result.counts.parity
    assert parity_failures([result]) == []


def test_parity_fails_for_wz_entry_whose_legacy_crop_is_stale(repo: tuple[Path, Entry]) -> None:
    root, entry = repo
    # legacy crop no longer matches anything, but the WZ sprite is on screen -> wz_only
    noise = np.random.default_rng(3).integers(0, 255, (16, 24, 3), dtype=np.uint8)
    cv2.imwrite(str(root / entry.legacy), noise)
    [result] = verify_live([entry], {"b.png": _frame_with(_sprite_bgra())}, root / "assets", root)
    assert result.counts.wz_only == 1
    assert [r.id for r in parity_failures([result])] == ["ui.buttons.ok"]


def test_containment() -> None:
    outer = Match(1.0, 0, 0, 100, 100)
    assert containment(outer, Match(1.0, 10, 10, 20, 20)) == 1.0
    assert containment(outer, Match(1.0, 90, 0, 20, 10)) == pytest.approx(0.5)
    assert containment(outer, Match(1.0, 200, 200, 5, 5)) == 0.0
    assert containment(outer, Match(1.0, 0, 0, 0, 0)) == 0.0
