"""The manifest: the second entry for a crop legacy still loads, on small made-up folders."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_assettools.catalog import Entry, Status, load_catalog, to_toml
from maple_assettools.cli import main
from maple_assettools.manifest import CROP_SUFFIX, crop_id, plan
from maple_contracts.assets import AssetManifest

OK_NODE = "UI/Basic.img/BtOK/normal/0"
NO_NODE = "UI/Basic.img/BtNO/normal/0"
UNPINNED = "game/ui.figure.standby.png"  # under assets/game, named by no entry: must survive


def _write(path: Path, image: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(path), image)
    return path


def _sprite(seed: int, size: tuple[int, int] = (20, 10)) -> np.ndarray:
    width, height = size
    image = np.random.default_rng(seed).integers(0, 256, (height, width, 4), dtype=np.uint8)
    image[..., 3] = 255
    image[0, 0, 3] = 0
    return image


def _crop(seed: int, size: tuple[int, int] = (24, 14)) -> np.ndarray:
    width, height = size
    return np.random.default_rng(seed).integers(0, 256, (height, width, 3), dtype=np.uint8)


class Repo:
    """A made-up repository: assets/ with crops and sprites, a catalog, and a WZ export beside it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.assets = root / "assets"
        self.wz = root / "raw"
        self.catalog = self.assets / "catalog.toml"
        self.manifest = self.assets / "manifest.json"

    def entries(self) -> list[Entry]:
        return load_catalog(self.catalog)

    def write_catalog(self, entries: list[Entry]) -> None:
        self.catalog.write_text(to_toml(entries), encoding="utf-8")

    def extract(self) -> int:
        return main(
            [
                *("extract", "--catalog", str(self.catalog), "--assets", str(self.assets), "--wz", str(self.wz)),
                *("--game-version", "v1"),
            ]
        )

    def game_files(self) -> dict[str, bytes]:
        return {p.relative_to(self.assets).as_posix(): p.read_bytes() for p in sorted((self.assets / "game").glob("*"))}


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    """Two catalog entries, extracted: a WZ button (its crop not pinned yet) and a screenshot-only label."""
    repo = Repo(tmp_path)
    _write(repo.wz / f"{OK_NODE}.png", _sprite(1))
    _write(repo.wz / f"{NO_NODE}.png", _sprite(2))
    (repo.wz / "properties.tsv").write_text("UI\\Basic.img\\BtNO\\normal\\0\\origin\tvec\t-3,-4\n", encoding="utf-8")
    _write(repo.assets / "ui/buttons/ok.png", _crop(3))
    _write(repo.assets / "ui/buttons/no.png", _crop(4))
    _write(repo.assets / "ui/text/label.png", _crop(5))
    _write(repo.assets / "ui/text/other.png", _crop(6))
    repo.write_catalog(
        [
            Entry("ui.buttons.ok", "assets/ui/buttons/ok.png", Status.WZ, OK_NODE, 0.99, 0.97),
            Entry("ui.text.label", "assets/ui/text/label.png", Status.LEGACY_SCREENSHOT),
        ]
    )
    assert repo.extract() == 0
    _write(repo.assets / UNPINNED, _sprite(7))
    return repo


def _with(repo: Repo, *added: Entry, pin_legacy: set[str] | frozenset[str] = frozenset()) -> None:
    """The catalog with ``added`` entries, sorted by id, and ``pin_legacy`` set on the ids named."""
    entries = [replace(e, pin_legacy=e.pin_legacy or e.id in pin_legacy) for e in [*repo.entries(), *added]]
    repo.write_catalog(sorted(entries, key=lambda e: e.id))


# --- the second entry: a crop legacy still loads ------------------------------------------------


def test_the_crops_id_is_the_entrys_id_with_a_fixed_suffix():
    assert CROP_SUFFIX == ".legacy_crop"
    assert crop_id("ui.buttons.ok") == "ui.buttons.ok.legacy_crop"


def test_a_pinned_crop_gets_a_second_entry_right_after_its_sprite(repo: Repo):
    _with(repo, pin_legacy={"ui.buttons.ok"})
    planned = plan(repo.entries(), repo.assets)
    assert [(p.id, p.file, p.source, p.wz_path) for p in planned] == [
        ("ui.buttons.ok", "game/ui.buttons.ok.png", "wz", OK_NODE),
        ("ui.buttons.ok.legacy_crop", "ui/buttons/ok.png", "legacy_screenshot", ""),
        ("ui.text.label", "ui/text/label.png", "legacy_screenshot", ""),
    ]


def test_the_full_extract_writes_the_second_entry_too(repo: Repo):
    _with(repo, pin_legacy={"ui.buttons.ok"})
    assert repo.extract() == 0
    by_id = AssetManifest.model_validate_json(repo.manifest.read_bytes()).by_id()
    crop = by_id["ui.buttons.ok.legacy_crop"]
    assert (crop.source, crop.wz_path, crop.file, crop.has_alpha) == (
        "legacy_screenshot",
        "",
        "ui/buttons/ok.png",
        False,
    )
    assert crop.sha256 == hashlib.sha256((repo.assets / "ui/buttons/ok.png").read_bytes()).hexdigest()
    assert by_id["ui.buttons.ok"].file == "game/ui.buttons.ok.png"


def test_pin_legacy_on_an_entry_without_a_sprite_is_refused(repo: Repo):
    _with(repo, pin_legacy={"ui.text.label"})
    with pytest.raises(ValueError, match="pin_legacy"):
        plan(repo.entries(), repo.assets)


def test_two_entries_naming_one_file_are_refused(repo: Repo):
    # the crop of ui.buttons.ok pinned twice: by its second entry and by a screenshot entry of its own
    _with(
        repo,
        Entry("ui.buttons.ok_again", "assets/ui/buttons/ok.png", Status.LEGACY_SCREENSHOT),
        pin_legacy={"ui.buttons.ok"},
    )
    with pytest.raises(ValueError, match="file"):
        plan(repo.entries(), repo.assets)


def test_two_files_that_differ_only_by_case_are_refused(repo: Repo):
    _with(
        repo,
        Entry("ui.buttons.ok_upper", "assets/UI/buttons/ok.png", Status.LEGACY_SCREENSHOT),
        pin_legacy={"ui.buttons.ok"},
    )
    with pytest.raises(ValueError, match="file"):
        plan(repo.entries(), repo.assets)


def test_a_catalog_id_equal_to_a_crops_id_is_refused(repo: Repo):
    _with(
        repo,
        Entry("ui.buttons.ok.legacy_crop", "assets/ui/buttons/no.png", Status.LEGACY_SCREENSHOT),
        pin_legacy={"ui.buttons.ok"},
    )
    with pytest.raises(ValueError, match="id"):
        plan(repo.entries(), repo.assets)


def test_two_ids_that_differ_only_by_case_are_refused(repo: Repo):
    # a sprite's id is its file name under assets/game: Windows would take the two for one file
    _with(repo, Entry("UI.buttons.ok", "assets/ui/buttons/no.png", Status.WZ, NO_NODE, 0.99, 0.97))
    with pytest.raises(ValueError, match="id"):
        plan(repo.entries(), repo.assets)


def test_the_catalog_keeps_pin_legacy_through_a_round_trip(repo: Repo):
    _with(repo, pin_legacy={"ui.buttons.ok"})
    assert "pin_legacy = true" in repo.catalog.read_text(encoding="utf-8")
    assert {e.id: e.pin_legacy for e in repo.entries()} == {"ui.buttons.ok": True, "ui.text.label": False}
