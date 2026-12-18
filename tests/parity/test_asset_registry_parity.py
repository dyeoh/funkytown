"""Parity: game sprites through ``maple_vision.assets.registry`` against the legacy loader.

The legacy side is ``legacy_assets_reference``, a frozen verbatim copy of ``load_game_asset``
(``legacy-baseline``). The new side is today's ``src/common/templates.load_game_asset``: the
adapter that serves a sprite the manifest pins from the ``AssetRegistry``, and reads anything
else as legacy did.

Gate (R3, second part): for every sprite legacy loads, and every file under ``assets/game``,
the adapter returns what legacy returns: None for None, otherwise an array with the same
type, shape, strides, flags and bytes, and the same lines printed. For every manifest entry
the registry serves the same image ``cv2.imread`` reads. With a missing file, a changed
file, a size mismatch, an id not in the manifest or no manifest, the adapter still returns
what legacy returns, and the start-up check names the fault.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_vision.assets.registry import AssetError, AssetFault, AssetRegistry
from src.common import templates

from . import legacy_assets_reference as legacy

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"
GAME = ASSETS / "game"
SOURCES = ROOT / "src"
LEGACY_LOADS = re.compile(r"load_game_asset\(\s*'([^']+)'")
# The manifest names this file, but it is not in the repository (docs/port-backlog.md).
KNOWN_MISSING = ("ui.dialog.lie_detector_passed_ok",)
# Ids a caller could pass that are not plain pinned sprites: in the manifest with a file
# elsewhere, on disk but not pinned, other spellings of a pinned id, and no id at all.
ODD_IDS = (
    None,
    "",
    "ui.dialog.revive",  # pinned, as a screenshot crop under ui/: legacy reads game/ui.dialog.revive.png
    "app.icon",
    "ui.dialog.lie_detector_passed_ok",  # pinned, file missing, and not under game/ anyway
    "ui.figure.standby",  # under assets/game, not in the manifest
    "map.minimap.user",
    "UI.CASH_SHOP.PET_UNSELECTED",  # another case: Windows finds the file, the manifest does not
    "ui.cash_shop.pet_unselected ",
    "../game/ui.cash_shop.pet_unselected",
    "game/ui.cash_shop.pet_unselected",
    "ui.cash_shop.pet_unselected.png",
    "does.not.exist",
    ["ui.cash_shop.pet_unselected"],  # not even a string
)


def assert_same_image(new, old) -> None:
    """Both None, or two arrays a caller cannot tell apart."""
    if old is None:
        assert new is None
        return
    assert type(new) is type(old) is np.ndarray
    assert new.dtype == old.dtype
    assert new.shape == old.shape
    assert new.strides == old.strides
    assert new.flags.c_contiguous == old.flags.c_contiguous
    assert new.flags.writeable == old.flags.writeable
    assert new.flags.owndata == old.flags.owndata
    assert new.tobytes() == old.tobytes()


def both_sides(capsys, assets_dir: Path, asset_id, *, quiet: bool):
    """(new, old, new output, old output) for one call of each loader on ``assets_dir``."""
    capsys.readouterr()
    old = legacy.load_game_asset(str(assets_dir), asset_id, quiet=quiet)
    old_out = capsys.readouterr().out
    new = templates.load_game_asset(asset_id, quiet=quiet)
    new_out = capsys.readouterr().out
    return new, old, new_out, old_out


def assert_same_load(capsys, assets_dir: Path, asset_id, *, quiet: bool = False) -> None:
    new, old, new_out, old_out = both_sides(capsys, assets_dir, asset_id, quiet=quiet)
    assert_same_image(new, old)
    assert new_out == old_out


def legacy_game_asset_ids() -> set[str]:
    """Every id the legacy sources pass to ``load_game_asset``."""
    ids: set[str] = set()
    for path in SOURCES.rglob("*.py"):
        ids.update(LEGACY_LOADS.findall(path.read_text(encoding="utf-8")))
    return ids


@pytest.fixture
def repo_assets(monkeypatch) -> Path:
    """The adapter on the repository's own assets folder, as the bot runs it."""
    monkeypatch.setattr(templates, "ASSETS_DIR", str(ASSETS))
    return ASSETS


# --- the sprites legacy loads ---------------------------------------------------------------


def test_the_lists_name_every_sprite_legacy_loads():
    used = legacy_game_asset_ids()
    assert used == set(templates.PINNED_GAME_ASSETS) | set(templates.UNPINNED_GAME_ASSETS)
    assert len(used) == len(templates.PINNED_GAME_ASSETS) + len(templates.UNPINNED_GAME_ASSETS)


def test_the_pinned_sprites_are_pinned_where_legacy_reads_them_and_the_others_are_not():
    registry = AssetRegistry.from_dir(ASSETS)
    for asset_id in templates.PINNED_GAME_ASSETS:
        assert registry.entry(asset_id).file == f"game/{asset_id}.png"
        assert registry.entry(asset_id).source == "wz"
    for asset_id in templates.UNPINNED_GAME_ASSETS:
        assert asset_id not in registry


@pytest.mark.parametrize("quiet", [False, True])
def test_every_sprite_legacy_loads_is_the_same_array(capsys, repo_assets: Path, quiet: bool):
    for asset_id in templates.PINNED_GAME_ASSETS + templates.UNPINNED_GAME_ASSETS:
        new, old, new_out, old_out = both_sides(capsys, repo_assets, asset_id, quiet=quiet)
        assert old is not None
        assert_same_image(new, old)
        assert new_out == old_out == ""


def test_the_pinned_sprites_come_from_the_registry(monkeypatch, repo_assets: Path):
    def no_legacy_read(asset_id, quiet):
        raise AssertionError(f"{asset_id} was read the legacy way")

    monkeypatch.setattr(templates, "_read_game_asset", no_legacy_read)
    for asset_id in templates.PINNED_GAME_ASSETS:
        assert templates.load_game_asset(asset_id).shape[2] == 4  # noqa: PLR2004 (BGRA)


def test_every_file_under_assets_game_loads_the_same(capsys, repo_assets: Path):
    ids = sorted(path.stem for path in GAME.glob("*.png"))
    assert len(ids) >= 75  # noqa: PLR2004 (the 66 pinned WZ sprites and 9 others, 2026-12-19)
    for asset_id in ids:
        assert_same_load(capsys, repo_assets, asset_id)


@pytest.mark.parametrize("quiet", [False, True])
@pytest.mark.parametrize("asset_id", ODD_IDS, ids=repr)
def test_odd_ids_load_as_legacy_loads_them(capsys, repo_assets: Path, asset_id, quiet: bool):
    assert_same_load(capsys, repo_assets, asset_id, quiet=quiet)


def test_the_same_sprite_twice_gives_two_arrays_as_legacy(repo_assets: Path):
    asset_id = templates.PINNED_GAME_ASSETS[0]
    first = templates.load_game_asset(asset_id)
    second = templates.load_game_asset(asset_id)
    old_first = legacy.load_game_asset(str(repo_assets), asset_id)
    old_second = legacy.load_game_asset(str(repo_assets), asset_id)
    assert (first is second) == (old_first is old_second)
    assert not np.shares_memory(first, second)


# --- every manifest entry -------------------------------------------------------------------


def test_the_registry_serves_every_pinned_image_as_opencv_reads_it():
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    registry = AssetRegistry.from_dir(ASSETS)
    served = 0
    for entry in manifest["entries"]:
        if entry["id"] in KNOWN_MISSING:
            continue
        assert_same_image(registry.load(entry["id"]), cv2.imread(str(ASSETS / entry["file"]), cv2.IMREAD_UNCHANGED))
        served += 1
    assert served == len(manifest["entries"]) - len(KNOWN_MISSING)


def test_the_committed_manifest_pins_the_files_of_the_repository_but_one():
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    registry = AssetRegistry.from_dir(ASSETS)
    with pytest.raises(AssetError) as error:
        registry.require(entry["id"] for entry in manifest["entries"])
    assert [(p.asset_id, p.fault) for p in error.value.problems] == [(KNOWN_MISSING[0], AssetFault.MISSING)]


def test_the_start_up_check_passes_on_the_repository(repo_assets: Path):
    assert templates.game_asset_problems() == []


# --- seeded faults --------------------------------------------------------------------------


@pytest.fixture
def seeded(tmp_path: Path, monkeypatch) -> Path:
    """A copy of the sprites legacy loads and of their manifest entries, with the adapter on it."""
    (tmp_path / "game").mkdir()
    for asset_id in templates.PINNED_GAME_ASSETS + templates.UNPINNED_GAME_ASSETS:
        shutil.copyfile(GAME / f"{asset_id}.png", tmp_path / "game" / f"{asset_id}.png")
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    manifest["entries"] = [e for e in manifest["entries"] if e["id"] in templates.PINNED_GAME_ASSETS]
    write_manifest(tmp_path, manifest)
    monkeypatch.setattr(templates, "ASSETS_DIR", str(tmp_path))
    return tmp_path


def write_manifest(assets_dir: Path, manifest: dict) -> None:
    (assets_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def edit_entry(assets_dir: Path, asset_id: str, **changes) -> None:
    manifest = json.loads((assets_dir / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["entries"]:
        if entry["id"] == asset_id:
            entry.update(changes)
    write_manifest(assets_dir, manifest)


def drop_entry(assets_dir: Path, asset_id: str) -> None:
    manifest = json.loads((assets_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest["entries"] = [e for e in manifest["entries"] if e["id"] != asset_id]
    write_manifest(assets_dir, manifest)


def assert_all_load_as_legacy(capsys, assets_dir: Path) -> None:
    for asset_id in templates.PINNED_GAME_ASSETS + templates.UNPINNED_GAME_ASSETS + ("does.not.exist",):
        for quiet in (False, True):
            assert_same_load(capsys, assets_dir, asset_id, quiet=quiet)


def test_with_nothing_wrong_the_seeded_copy_passes(capsys, seeded: Path):
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems() == []


def test_a_missing_sprite_gives_none_and_the_legacy_warning(capsys, seeded: Path):
    asset_id = templates.PINNED_GAME_ASSETS[1]
    (seeded / "game" / f"{asset_id}.png").unlink()
    new, old, new_out, old_out = both_sides(capsys, seeded, asset_id, quiet=False)
    assert new is None and old is None
    assert new_out == old_out == f"[!] Warning: Failed to load game asset: {asset_id}\n"
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems() == [f"Game asset {asset_id}: missing (no file game/{asset_id}.png)"]


def test_a_changed_sprite_is_still_served_as_legacy_and_reported(capsys, seeded: Path):
    asset_id = templates.PINNED_GAME_ASSETS[0]
    path = seeded / "game" / f"{asset_id}.png"
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    image[0, 0, 0] ^= 1
    cv2.imwrite(str(path), image)
    new, old, _, _ = both_sides(capsys, seeded, asset_id, quiet=False)
    assert old is not None and old[0, 0, 0] == image[0, 0, 0]
    assert_same_image(new, old)
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.game_asset_problems()
    assert len(problems) == 1
    assert problems[0].startswith(f"Game asset {asset_id}: changed (sha256 ")


def test_a_size_unlike_the_manifest_is_served_as_legacy_and_reported(capsys, seeded: Path):
    asset_id = templates.PINNED_GAME_ASSETS[0]
    edit_entry(seeded, asset_id, width=1)
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.game_asset_problems()
    assert len(problems) == 1
    assert problems[0].startswith(f"Game asset {asset_id}: size (")


def test_a_sprite_dropped_from_the_manifest_loads_as_legacy_and_is_reported(capsys, seeded: Path):
    asset_id = templates.PINNED_GAME_ASSETS[1]
    drop_entry(seeded, asset_id)
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems() == [f"Game asset {asset_id}: unknown (not in the manifest)"]


def test_every_fault_at_once_is_reported_line_by_line(capsys, seeded: Path):
    first, second = templates.PINNED_GAME_ASSETS
    edit_entry(seeded, first, height=2)
    (seeded / "game" / f"{second}.png").unlink()
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.game_asset_problems()
    assert [line.split(":")[1].split()[0] for line in problems] == ["size", "missing"]


@pytest.mark.parametrize("text", [None, "", "{}", "not json"], ids=["absent", "empty", "no entries", "not json"])
def test_without_a_readable_manifest_every_sprite_loads_as_legacy(capsys, seeded: Path, text):
    (seeded / "manifest.json").unlink()
    if text is not None:
        (seeded / "manifest.json").write_text(text, encoding="utf-8")
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.game_asset_problems()
    assert len(problems) == 1
    assert problems[0].startswith("Asset manifest unreadable: ")


def test_a_missing_unpinned_sprite_is_not_a_start_up_problem(capsys, seeded: Path):
    # legacy loads the Lie Detector's OK button quietly, as optional; the check keeps it so
    (seeded / "game" / f"{templates.UNPINNED_GAME_ASSETS[0]}.png").unlink()
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems() == []
