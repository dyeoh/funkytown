"""The manifest: the second entry for a crop legacy loads, and ``extract --add-only``, on small made-up folders."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_assettools import manifest as manifest_module
from maple_assettools.catalog import Entry, Status, load_catalog, to_toml
from maple_assettools.cli import extract_cmd, main
from maple_assettools.manifest import (
    CROP_SUFFIX,
    add_missing,
    copy_new,
    crop_id,
    plan,
    read_manifest,
    serialise,
    spelled_as_on_disk,
    write_manifest,
)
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

    def add_only(self, *, wz: Path | None = None) -> int:
        return main(
            [
                *("extract", "--add-only", "--catalog", str(self.catalog), "--assets", str(self.assets)),
                *("--wz", str(wz or self.wz)),
            ]
        )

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


def _entry_texts(text: str) -> list[str]:
    """Each entry of a written manifest as its own text (the indent ``extract`` writes)."""
    data = json.loads(text)
    return [json.dumps(entry, indent=2) for entry in data["entries"]]


def _header(text: str) -> dict[str, object]:
    return {key: value for key, value in json.loads(text).items() if key != "entries"}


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
    by_id = read_manifest(repo.manifest).by_id()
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


# --- extract --add-only ---------------------------------------------------------------------------


def test_with_nothing_to_add_nothing_changes(repo: Repo, tmp_path: Path):
    before, game = repo.manifest.read_bytes(), repo.game_files()
    assert repo.add_only(wz=tmp_path / "no_export") == 0
    assert repo.manifest.read_bytes() == before
    assert repo.game_files() == game


def test_a_screenshot_crop_is_added_without_the_export(repo: Repo, tmp_path: Path):
    before, game = repo.manifest.read_text(encoding="utf-8"), repo.game_files()
    _with(repo, Entry("ui.text.other", "assets/ui/text/other.png", Status.LEGACY_SCREENSHOT))
    assert repo.add_only(wz=tmp_path / "no_export") == 0
    after = repo.manifest.read_text(encoding="utf-8")
    assert [e["id"] for e in json.loads(after)["entries"]] == ["ui.buttons.ok", "ui.text.label", "ui.text.other"]
    assert _entry_texts(after)[:2] == _entry_texts(before)
    assert _header(after) == _header(before)
    assert repo.game_files() == game
    # the text itself, not a reading of it: the old file up to its last entry starts the new one
    kept = before.removesuffix("\n  ]\n}\n")
    assert kept != before
    assert after.startswith(f"{kept},\n")
    added = read_manifest(repo.manifest).by_id()["ui.text.other"]
    assert (added.source, added.wz_path, added.file) == ("legacy_screenshot", "", "ui/text/other.png")


def test_a_wz_entrys_crop_is_added_after_its_sprite_without_the_export(repo: Repo, tmp_path: Path):
    before, game = repo.manifest.read_text(encoding="utf-8"), repo.game_files()
    _with(repo, pin_legacy={"ui.buttons.ok"})
    assert repo.add_only(wz=tmp_path / "no_export") == 0
    after = repo.manifest.read_text(encoding="utf-8")
    ids = [e["id"] for e in json.loads(after)["entries"]]
    assert ids == ["ui.buttons.ok", "ui.buttons.ok.legacy_crop", "ui.text.label"]
    assert [text for text in _entry_texts(after) if json.loads(text)["id"] in ("ui.buttons.ok", "ui.text.label")] == (
        _entry_texts(before)
    )
    assert _header(after) == _header(before)
    assert repo.game_files() == game
    # only lines were added: every line of the old file is still there, in order
    old_lines, new_lines = before.splitlines(), iter(after.splitlines())
    assert all(any(line == new for new in new_lines) for line in old_lines)


def test_a_new_wz_entry_is_added_from_the_export(repo: Repo):
    game = repo.game_files()
    _with(repo, Entry("ui.buttons.no", "assets/ui/buttons/no.png", Status.REVIEW, NO_NODE, 0.9, 0.8))
    assert repo.add_only() == 0
    entry = read_manifest(repo.manifest).by_id()["ui.buttons.no"]
    assert (entry.source, entry.wz_path, entry.file, entry.origin) == (
        "wz",
        NO_NODE,
        "game/ui.buttons.no.png",
        (-3, -4),
    )
    assert (repo.assets / entry.file).read_bytes() == (repo.wz / f"{NO_NODE}.png").read_bytes()
    assert {name: data for name, data in repo.game_files().items() if name != entry.file} == game


def test_a_new_wz_entry_without_the_export_stops_and_writes_nothing(repo: Repo, tmp_path: Path):
    before, game = repo.manifest.read_bytes(), repo.game_files()
    _with(
        repo,
        Entry("ui.buttons.no", "assets/ui/buttons/no.png", Status.WZ, NO_NODE, 0.99, 0.97),
        Entry("ui.text.other", "assets/ui/text/other.png", Status.LEGACY_SCREENSHOT),
    )
    assert repo.add_only(wz=tmp_path / "no_export") == 1
    assert repo.manifest.read_bytes() == before  # the crop that could be added is not: all or nothing
    assert repo.game_files() == game
    addition = add_missing(repo.entries(), repo.assets, tmp_path / "no_export", read_manifest(repo.manifest))
    assert addition.added == []
    assert len(addition.problems) == 1
    assert addition.problems[0].startswith("ui.buttons.no: needs the WZ export")


def test_an_existing_entry_whose_file_changed_stops_and_writes_nothing(repo: Repo):
    before, game = repo.manifest.read_bytes(), repo.game_files()
    _write(repo.assets / "ui/text/label.png", _crop(99))
    _with(repo, Entry("ui.text.other", "assets/ui/text/other.png", Status.LEGACY_SCREENSHOT))
    assert repo.add_only() == 1
    assert repo.manifest.read_bytes() == before
    assert repo.game_files() == game
    problems = add_missing(repo.entries(), repo.assets, repo.wz, read_manifest(repo.manifest)).problems
    assert len(problems) == 1
    assert problems[0].startswith("ui.text.label: ui/text/label.png no longer matches its entry (sha256 ")


def test_an_existing_sprite_that_changed_stops_and_is_not_refreshed(repo: Repo):
    before = repo.manifest.read_bytes()
    _write(repo.assets / "game/ui.buttons.ok.png", _sprite(42))
    changed = repo.game_files()
    _with(repo, pin_legacy={"ui.buttons.ok"})
    assert repo.add_only() == 1  # the export is at hand, and still nothing is copied from it
    assert repo.manifest.read_bytes() == before
    assert repo.game_files() == changed


def test_an_existing_entry_the_catalog_moved_or_dropped_stops(repo: Repo):
    current = read_manifest(repo.manifest)
    entries = repo.entries()
    before, game = repo.manifest.read_bytes(), repo.game_files()
    moved = [replace(entries[0], wz_path=NO_NODE), entries[1]]
    addition = add_missing(moved, repo.assets, repo.wz, current)
    assert addition.problems == [f"ui.buttons.ok: wz_path is '{OK_NODE}' in the manifest, '{NO_NODE}' by the catalog"]
    assert (addition.added, addition.created, addition.manifest) == ([], [], current)
    addition = add_missing(entries[:1], repo.assets, repo.wz, current)
    assert addition.problems == ["ui.text.label: in the manifest, not asked for by the catalog"]
    assert (addition.added, addition.created, addition.manifest) == ([], [], current)
    assert (repo.manifest.read_bytes(), repo.game_files()) == (before, game)
    repo.write_catalog(entries[:1])
    assert repo.add_only() == 1  # the same through the command
    assert (repo.manifest.read_bytes(), repo.game_files()) == (before, game)


def test_a_new_wz_entry_whose_sprite_is_there_already_is_pinned_as_it_is(repo: Repo):
    # one of the sprites under assets/game that no entry names, catalogued later
    standby = "UI/UIWindow.img/Figure/standby/0"
    (repo.wz / standby).parent.mkdir(parents=True)
    (repo.wz / f"{standby}.png").write_bytes((repo.assets / UNPINNED).read_bytes())
    game = repo.game_files()
    _with(repo, Entry("ui.figure.standby", "assets/game/ui.figure.standby.png", Status.WZ, standby, 1.0, 1.0))
    assert repo.add_only() == 0
    assert repo.game_files() == game
    assert read_manifest(repo.manifest).by_id()["ui.figure.standby"].file == UNPINNED


def test_a_new_wz_entry_whose_sprite_there_differs_from_the_export_stops(repo: Repo):
    standby = "UI/UIWindow.img/Figure/standby/0"
    _write(repo.wz / f"{standby}.png", _sprite(8))
    before, game = repo.manifest.read_bytes(), repo.game_files()
    _with(repo, Entry("ui.figure.standby", "assets/game/ui.figure.standby.png", Status.WZ, standby, 1.0, 1.0))
    assert repo.add_only() == 1
    assert repo.manifest.read_bytes() == before
    assert repo.game_files() == game


def test_an_unpinned_sprite_under_game_survives_add_only_but_not_the_full_extract(repo: Repo, tmp_path: Path):
    _with(repo, Entry("ui.text.other", "assets/ui/text/other.png", Status.LEGACY_SCREENSHOT))
    assert repo.add_only(wz=tmp_path / "no_export") == 0
    assert (repo.assets / UNPINNED).exists()
    assert repo.extract() == 0  # the full extract prunes it: why add-only exists
    assert not (repo.assets / UNPINNED).exists()


def test_a_second_run_changes_nothing(repo: Repo, tmp_path: Path):
    _with(
        repo,
        Entry("ui.buttons.no", "assets/ui/buttons/no.png", Status.WZ, NO_NODE, 0.99, 0.97),
        Entry("ui.text.other", "assets/ui/text/other.png", Status.LEGACY_SCREENSHOT),
        pin_legacy={"ui.buttons.ok"},
    )
    assert repo.add_only() == 0
    once, game = repo.manifest.read_bytes(), repo.game_files()
    assert repo.add_only(wz=tmp_path / "no_export") == 0
    assert repo.manifest.read_bytes() == once
    assert repo.game_files() == game


def test_add_only_from_no_entries_gives_the_full_extracts_entries(repo: Repo):
    _with(
        repo,
        Entry("ui.buttons.no", "assets/ui/buttons/no.png", Status.WZ, NO_NODE, 0.99, 0.97),
        Entry("ui.text.other", "assets/ui/text/other.png", Status.LEGACY_SCREENSHOT),
        pin_legacy={"ui.buttons.ok"},
    )
    empty = read_manifest(repo.manifest).model_copy(update={"entries": []})
    added = add_missing(repo.entries(), repo.assets, repo.wz, empty).manifest.entries
    assert repo.extract() == 0
    assert added == read_manifest(repo.manifest).entries


def test_a_manifest_in_another_form_is_refused(repo: Repo):
    compact = AssetManifest.model_validate_json(repo.manifest.read_bytes()).model_dump_json()
    repo.manifest.write_text(compact, encoding="utf-8")
    _with(repo, Entry("ui.text.other", "assets/ui/text/other.png", Status.LEGACY_SCREENSHOT))
    assert repo.add_only() == 1
    assert repo.manifest.read_text(encoding="utf-8") == compact


def test_a_manifest_with_crlf_line_ends_is_read_and_written_with_lf(repo: Repo):
    text = repo.manifest.read_text(encoding="utf-8")
    repo.manifest.write_bytes(text.replace("\n", "\r\n").encode())
    assert read_manifest(repo.manifest) == AssetManifest.model_validate_json(text)
    _with(repo, Entry("ui.text.other", "assets/ui/text/other.png", Status.LEGACY_SCREENSHOT))
    assert repo.add_only() == 0
    assert b"\r\n" not in repo.manifest.read_bytes()
    assert serialise(read_manifest(repo.manifest)) == repo.manifest.read_text(encoding="utf-8")


def test_no_manifest_is_refused(repo: Repo):
    repo.manifest.unlink()
    assert repo.add_only() == 1
    assert not repo.manifest.exists()


def test_a_game_version_with_add_only_is_refused(repo: Repo):
    with pytest.raises(SystemExit) as stopped:
        main(["extract", "--add-only", "--assets", str(repo.assets), "--game-version", "v2"])
    assert stopped.value.code == 2  # argparse's usage error
    with pytest.raises(ValueError, match="game version"):  # and for a caller of the function itself
        extract_cmd(repo.catalog, repo.assets, repo.wz, "v2", add_only=True)


# --- found in review: a half-done addition, a catalog that cannot be used, spelling ---------------


def _two_new_sprites(repo: Repo) -> None:
    standby = "UI/UIWindow.img/Figure/other/0"
    _write(repo.wz / f"{standby}.png", _sprite(9))
    _with(
        repo,
        Entry("ui.buttons.no", "assets/ui/buttons/no.png", Status.WZ, NO_NODE, 0.99, 0.97),
        Entry("ui.figure.other", "assets/ui/text/other.png", Status.WZ, standby, 0.99, 0.97),
    )


def test_a_sprite_that_cannot_be_copied_takes_back_the_ones_copied_before_it(repo: Repo, monkeypatch):
    before, game = repo.manifest.read_bytes(), repo.game_files()
    _two_new_sprites(repo)
    copied: list[Path] = []

    def second_copy_fails(source: Path, target: Path, expected_sha256: str) -> None:
        if copied:
            raise OSError("disk full")
        copy_new(source, target, expected_sha256)
        copied.append(target)

    monkeypatch.setattr(manifest_module, "copy_new", second_copy_fails)
    assert repo.add_only() == 1
    assert len(copied) == 1  # one sprite was copied, then the next failed
    assert repo.manifest.read_bytes() == before
    assert repo.game_files() == game


def test_a_manifest_that_cannot_be_written_is_left_whole_and_the_new_sprites_go(repo: Repo, monkeypatch):
    before, game = repo.manifest.read_bytes(), repo.game_files()
    _two_new_sprites(repo)

    def replace_fails(_beside: Path, _target: Path) -> None:
        raise OSError("access denied")

    monkeypatch.setattr(Path, "replace", replace_fails)
    assert repo.add_only() == 1
    assert repo.manifest.read_bytes() == before
    assert repo.game_files() == game
    assert sorted(p.name for p in repo.assets.iterdir() if p.is_file()) == ["catalog.toml", "manifest.json"]


def test_the_manifest_is_put_in_place_in_one_step(repo: Repo):
    manifest = read_manifest(repo.manifest)
    write_manifest(repo.manifest, manifest.model_copy(update={"game_version": "v9"}))
    assert read_manifest(repo.manifest).game_version == "v9"
    assert not repo.manifest.with_name("manifest.json.tmp").exists()


def test_a_sprite_is_never_copied_over_a_file_that_is_there(tmp_path: Path):
    source, target = _write(tmp_path / "raw/a.png", _sprite(1)), _write(tmp_path / "game/a.png", _sprite(2))
    there = target.read_bytes()
    with pytest.raises(FileExistsError):
        copy_new(source, target, hashlib.sha256(source.read_bytes()).hexdigest())
    assert target.read_bytes() == there


def test_a_sprite_that_changed_since_it_was_described_is_not_copied(tmp_path: Path):
    source, target = _write(tmp_path / "raw/a.png", _sprite(1)), tmp_path / "game/a.png"
    described = hashlib.sha256(source.read_bytes()).hexdigest()
    _write(source, _sprite(2))
    with pytest.raises(OSError, match="changed"):
        copy_new(source, target, described)
    assert not target.exists()


def test_a_catalog_that_cannot_be_used_stops_the_command_without_a_traceback(repo: Repo, capsys):
    before, game = repo.manifest.read_bytes(), repo.game_files()
    _with(repo, pin_legacy={"ui.text.label"})  # pin_legacy on an entry with no sprite
    assert repo.add_only() == 1
    assert "pin_legacy" in capsys.readouterr().out
    repo.catalog.write_text("[[asset]\nid = ", encoding="utf-8")  # not TOML
    assert repo.add_only() == 1
    repo.catalog.unlink()
    assert repo.add_only() == 1
    assert (repo.manifest.read_bytes(), repo.game_files()) == (before, game)


def test_a_manifest_with_one_id_twice_stops_the_command(repo: Repo):
    manifest = read_manifest(repo.manifest)
    twice = manifest.model_copy(update={"entries": [*manifest.entries, manifest.entries[0]]})
    repo.manifest.write_text(serialise(twice), encoding="utf-8", newline="\n")
    before = repo.manifest.read_bytes()
    _with(repo, Entry("ui.text.other", "assets/ui/text/other.png", Status.LEGACY_SCREENSHOT))
    assert repo.add_only() == 1
    assert repo.manifest.read_bytes() == before


def test_new_entries_before_every_entry_there_go_first_in_catalog_order(repo: Repo, tmp_path: Path):
    _write(repo.assets / "a/first.png", _crop(10))
    _write(repo.assets / "a/second.png", _crop(11))
    _with(
        repo,
        Entry("a.first", "assets/a/first.png", Status.LEGACY_SCREENSHOT),
        Entry("a.second", "assets/a/second.png", Status.LEGACY_SCREENSHOT),
    )
    assert repo.add_only(wz=tmp_path / "no_export") == 0
    ids = [entry.id for entry in read_manifest(repo.manifest).entries]
    assert ids == ["a.first", "a.second", "ui.buttons.ok", "ui.text.label"]


@pytest.mark.parametrize("legacy", ["assets/ui/../ui/text/other.png", "assets/../outside.png"])
def test_a_file_named_a_roundabout_way_is_refused(repo: Repo, legacy: str):
    _with(repo, Entry("ui.text.other", legacy, Status.LEGACY_SCREENSHOT))
    with pytest.raises(ValueError, match="plain path"):
        plan(repo.entries(), repo.assets)


@pytest.mark.parametrize("asset_id", ["ui/other", "..\\other", ""])
def test_an_id_that_is_not_one_file_name_is_refused(repo: Repo, asset_id: str):
    entries = [*repo.entries(), Entry(asset_id, "assets/ui/buttons/no.png", Status.WZ, NO_NODE, 0.99, 0.97)]
    with pytest.raises(ValueError, match="file name"):
        plan(entries, repo.assets)


def test_spelling_is_checked_against_what_the_folders_list(repo: Repo):
    assert spelled_as_on_disk(repo.assets, "ui/buttons/ok.png")
    assert not spelled_as_on_disk(repo.assets, "ui/Buttons/ok.png")
    assert not spelled_as_on_disk(repo.assets, "ui/buttons/OK.png")
    assert not spelled_as_on_disk(repo.assets, "ui/buttons/missing.png")
    assert not spelled_as_on_disk(repo.assets, "ui/buttons/ok.png/deeper")


def test_a_crop_spelled_in_another_letter_case_is_not_added(repo: Repo, tmp_path: Path, capsys):
    # Windows opens ui/text/OTHER.png as ui/text/other.png; a case-sensitive file system finds no such file
    before = repo.manifest.read_bytes()
    _with(repo, Entry("ui.text.other", "assets/ui/text/OTHER.png", Status.LEGACY_SCREENSHOT))
    assert repo.add_only(wz=tmp_path / "no_export") == 1
    assert "ui.text.other: " in capsys.readouterr().out
    assert repo.manifest.read_bytes() == before
