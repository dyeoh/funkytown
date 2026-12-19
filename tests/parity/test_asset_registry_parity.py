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

import ast
import hashlib
import json
import shutil
import struct
import tomllib
import zlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_assettools.sources import find_sources, load_template
from maple_assettools.sprites import iter_sprites
from maple_vision.assets.registry import AssetError, AssetFault, AssetRegistry
from maple_vision.matching.search import score_map
from src.common import templates

from . import legacy_assets_reference as legacy

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"
GAME = ASSETS / "game"
LEGACY_CODE = (ROOT / "main.py", ROOT / "src", ROOT / "resources")  # everything legacy runs
LOADER = "load_game_asset"
# Manifest entries whose file is not in the repository: none since the stale
# ui.dialog.lie_detector_passed_ok gave way to the OK button sprites (2026-12-20).
KNOWN_MISSING: tuple[str, ...] = ()
# The real pass notice, cut from frames of passed rounds (Maple, 2026-11-30 and 2026-12-09), and its OK button's place.
PASS_NOTICES = {"passed_notice_real.png": (172, 124), "passed_notice_violetta.png": (162, 94)}
LIE_DETECTOR_FIXTURES = ROOT / "tests" / "fixtures" / "lie_detector"
OPAQUE = 255
# Ids a caller could pass that are not plain pinned sprites: in the manifest with a file
# elsewhere, on disk but not pinned, other spellings of a pinned id, and no id at all.
ODD_IDS = (
    None,
    "",
    "ui.dialog.revive",  # pinned, as a screenshot crop under ui/: legacy reads game/ui.dialog.revive.png
    "app.icon",
    "ui.dialog.lie_detector_passed_ok",  # the stale entry dropped from the manifest
    "ui.buttons.ok.legacy_crop",  # a second entry: pins the crop ui/buttons/ok.png, not a sprite under game/
    "ui.buttons.ok",  # pinned as a WZ sprite, its crop by the entry above: legacy reads game/ui.buttons.ok.png
    "UI.BUTTONS.OK.LEGACY_CROP",
    "ui.macro.btok_normal.png",  # a pinned sprite's file name, not its id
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


def scan_loads(source: str, where: str = "<source>") -> tuple[set[str], list[str]]:
    """The ids ``source`` passes to ``load_game_asset``, and every use whose id cannot be read.

    Any spelling of a call counts: quotes of either kind, the id by keyword, the function
    reached through a module. A call with an id that is not a literal string, or the
    function used other than by calling it, is listed as unreadable.
    """
    ids: set[str] = set()
    unreadable: list[str] = []
    callees: set[int] = set()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or loader_name(node.func) != LOADER:
            continue
        callees.add(id(node.func))
        arg = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "asset_id"), None)
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            ids.add(arg.value)
        else:
            unreadable.append(f"{where}:{node.lineno}")
    for node in ast.walk(tree):
        if loader_name(node) == LOADER and id(node) not in callees:
            unreadable.append(f"{where}:{node.lineno}")
    return ids, unreadable


def loader_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def legacy_game_asset_ids() -> tuple[set[str], list[str]]:
    """Every id legacy code passes to ``load_game_asset``, and every use whose id cannot be read."""
    ids: set[str] = set()
    unreadable: list[str] = []
    for root in LEGACY_CODE:
        for path in [root] if root.is_file() else sorted(root.rglob("*.py")):
            found, odd = scan_loads(path.read_text(encoding="utf-8-sig"), str(path.relative_to(ROOT)))
            ids |= found
            unreadable += odd
    return ids, unreadable


@pytest.fixture(autouse=True)
def fresh_registries():
    """Each test starts with no registry kept from another, and leaves none behind."""
    templates._REGISTRIES.clear()  # noqa: SLF001 (test isolation)
    yield
    templates._REGISTRIES.clear()  # noqa: SLF001


@pytest.fixture
def repo_assets(monkeypatch) -> Path:
    """The adapter on the repository's own assets folder, as the bot runs it."""
    monkeypatch.setattr(templates, "ASSETS_DIR", str(ASSETS))
    return ASSETS


# --- the sprites legacy loads ---------------------------------------------------------------


def test_the_scan_finds_every_spelling_of_a_call():
    source = """
from src.common.templates import load_game_asset
from src.common import templates
a = load_game_asset('single')
b = load_game_asset("double")
c = load_game_asset(asset_id='keyword', quiet=True)
d = templates.load_game_asset(
    "through.a.module")
e = load_game_asset(f"made.{a}")
f = load_game_asset(NAME)
loader = load_game_asset
g = load_game_asset()
"""
    ids, unreadable = scan_loads(source)
    assert ids == {"single", "double", "keyword", "through.a.module"}
    assert unreadable == ["<source>:9", "<source>:10", "<source>:12", "<source>:11"]


def test_the_lists_name_every_sprite_legacy_loads():
    used, unreadable = legacy_game_asset_ids()
    assert unreadable == []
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


def test_the_committed_manifest_pins_the_files_of_the_repository():
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    assert KNOWN_MISSING == ()
    assert "ui.dialog.lie_detector_passed_ok" not in {entry["id"] for entry in manifest["entries"]}
    AssetRegistry.from_dir(ASSETS).require(entry["id"] for entry in manifest["entries"])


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
    first, second = templates.PINNED_GAME_ASSETS[:2]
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


def test_a_missing_ok_button_sprite_loads_as_legacy_and_is_now_reported(capsys, seeded: Path):
    # legacy loads the Lie Detector's OK button quietly, as optional: still None and silent,
    # but since it is pinned (2026-12-20) the start-up check names the missing file
    asset_id = "ui.macro.btok_mouseover"
    (seeded / "game" / f"{asset_id}.png").unlink()
    new, old, new_out, old_out = both_sides(capsys, seeded, asset_id, quiet=True)
    assert new is None and old is None
    assert new_out == old_out == ""
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems() == [f"Game asset {asset_id}: missing (no file game/{asset_id}.png)"]


def test_the_ok_button_sprites_are_pinned_as_the_wz_nodes():
    registry = AssetRegistry.from_dir(ASSETS)
    nodes = {
        "ui.macro.btok_normal": "UI/UIWindow2.img/Macro/btOK/normal/0",
        "ui.macro.btok_mouseover": "UI/UIWindow2.img/Macro/btOK/mouseOver/0",
    }
    for asset_id, wz_path in nodes.items():
        assert asset_id in templates.PINNED_GAME_ASSETS
        entry = registry.entry(asset_id)
        assert (entry.wz_path, entry.source, entry.has_alpha) == (wz_path, "wz", True)
        assert hashlib.sha256((GAME / f"{asset_id}.png").read_bytes()).hexdigest() == entry.sha256


# --- review points (2026-12-19) ----------------------------------------------------------------


def outcome(load):
    """What a call gave: ("value", result) or ("raised", the exception's type)."""
    try:
        return "value", load()
    except Exception as error:  # noqa: BLE001 (any exception is part of what legacy does)
        return "raised", type(error)


def assert_same_outcome(capsys, assets_dir: Path, asset_id, *, quiet: bool = False) -> None:
    capsys.readouterr()
    old = outcome(lambda: legacy.load_game_asset(str(assets_dir), asset_id, quiet=quiet))
    old_out = capsys.readouterr().out
    new = outcome(lambda: templates.load_game_asset(asset_id, quiet=quiet))
    new_out = capsys.readouterr().out
    assert new[0] == old[0]
    if old[0] == "raised":
        assert new[1] is old[1]
    else:
        assert_same_image(new[1], old[1])
    assert new_out == old_out


def png_header(width: int, height: int) -> bytes:
    """A PNG that claims ``width`` x ``height``: OpenCV raises on it, in imread and imdecode alike."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\0")) + chunk(b"IEND", b"")


def pin_file(assets_dir: Path, asset_id: str, data: bytes, **changes) -> None:
    """Write ``data`` as the sprite of ``asset_id`` and pin its sha256, as a fresh extraction would."""
    (assets_dir / "game" / f"{asset_id}.png").write_bytes(data)
    edit_entry(assets_dir, asset_id, sha256=hashlib.sha256(data).hexdigest(), **changes)


def add_entry(assets_dir: Path, **entry) -> None:
    manifest = json.loads((assets_dir / "manifest.json").read_text(encoding="utf-8"))
    template = dict(manifest["entries"][0])
    template.update(entry)
    manifest["entries"].append(template)
    write_manifest(assets_dir, manifest)


def test_a_pinned_sprite_opencv_refuses_raises_as_legacy_and_is_reported(capsys, seeded: Path):
    asset_id = templates.PINNED_GAME_ASSETS[0]
    pin_file(seeded, asset_id, png_header(100_000, 100_000))
    for quiet in (False, True):
        assert_same_outcome(capsys, seeded, asset_id, quiet=quiet)
    problems = templates.game_asset_problems()
    assert len(problems) == 1
    assert problems[0].startswith(f"Game asset {asset_id}: unreadable (")


def test_an_id_with_a_null_character_loads_as_legacy(capsys, seeded: Path):
    asset_id = "ui.cash_shop.null\0id"
    add_entry(seeded, id=asset_id, file=f"game/{asset_id}.png")
    for quiet in (False, True):
        assert_same_outcome(capsys, seeded, asset_id, quiet=quiet)


@pytest.mark.parametrize(
    "text",
    [
        '{"extracted_at": "2026-12-19T00:00:00Z", "entries": [{"id": 1}]}',
        "[" * 100_000 + "]" * 100_000,
        '{"a":' * 100_000 + "1" + "}" * 100_000,
    ],
    ids=["wrong types", "deep list", "deep object"],
)
def test_a_manifest_of_the_wrong_shape_leaves_every_sprite_as_legacy(capsys, seeded: Path, text: str):
    (seeded / "manifest.json").write_text(text, encoding="utf-8")
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.game_asset_problems()
    assert len(problems) == 1
    assert problems[0].startswith("Asset manifest unreadable: ")


def test_a_manifest_that_is_not_utf8_leaves_every_sprite_as_legacy(capsys, seeded: Path):
    (seeded / "manifest.json").write_bytes(b"\xff\xfe{")
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems()[0].startswith("Asset manifest unreadable: ")


def test_a_manifest_that_is_a_folder_leaves_every_sprite_as_legacy(capsys, seeded: Path):
    (seeded / "manifest.json").unlink()
    (seeded / "manifest.json").mkdir()
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems()[0].startswith("Asset manifest unreadable: ")


def test_a_manifest_that_repeats_an_id_leaves_every_sprite_as_legacy(capsys, seeded: Path):
    manifest = json.loads((seeded / "manifest.json").read_text(encoding="utf-8"))
    manifest["entries"].append(manifest["entries"][0])
    write_manifest(seeded, manifest)
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems()[0].startswith("Asset manifest unreadable: ")


def test_an_unexpected_error_building_the_registry_leaves_every_sprite_as_legacy(capsys, seeded: Path, monkeypatch):
    def broken(_assets_dir):
        raise RuntimeError("not foreseen")

    monkeypatch.setattr(AssetRegistry, "from_dir", broken)
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems() == ["Asset manifest unreadable: RuntimeError: not foreseen"]


def test_an_unexpected_error_loading_leaves_every_sprite_as_legacy(capsys, seeded: Path, monkeypatch):
    def broken(_registry, _asset_id):
        raise MemoryError

    monkeypatch.setattr(AssetRegistry, "load", broken)
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.game_asset_problems()
    assert len(problems) == 1
    assert problems[0].startswith("Asset registry error: MemoryError")


def test_a_pinned_sprite_the_manifest_puts_elsewhere_is_reported(capsys, seeded: Path):
    asset_id = templates.PINNED_GAME_ASSETS[0]
    (seeded / "ui").mkdir()
    shutil.copyfile(seeded / "game" / f"{asset_id}.png", seeded / "ui" / "elsewhere.png")
    edit_entry(seeded, asset_id, file="ui/elsewhere.png")
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems() == [
        f"Game asset {asset_id}: pinned at ui/elsewhere.png, but legacy reads game/{asset_id}.png"
    ]


def test_a_sprite_above_the_assets_folder_loads_as_legacy(capsys, tmp_path: Path, monkeypatch):
    assets_dir = tmp_path / "assets"
    (assets_dir / "game").mkdir(parents=True)
    shutil.copyfile(GAME / f"{templates.PINNED_GAME_ASSETS[0]}.png", tmp_path / "outside.png")
    entry = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))["entries"][0]
    asset_id = "../../outside"
    entry.update(id=asset_id, file=f"game/{asset_id}.png")
    data = (tmp_path / "outside.png").read_bytes()
    entry.update(sha256=hashlib.sha256(data).hexdigest())
    write_manifest(assets_dir, {**json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8")), "entries": [entry]})
    monkeypatch.setattr(templates, "ASSETS_DIR", str(assets_dir))
    new, old, new_out, old_out = both_sides(capsys, assets_dir, asset_id, quiet=False)
    assert old is not None
    assert_same_image(new, old)
    assert new_out == old_out
    with pytest.raises(AssetError) as error:
        AssetRegistry.from_dir(assets_dir).load(asset_id)
    assert [p.fault for p in error.value.problems] == [AssetFault.OUTSIDE]


def test_a_manifest_that_appears_after_the_first_load_is_used(capsys, seeded: Path, monkeypatch):
    manifest = (seeded / "manifest.json").read_bytes()
    (seeded / "manifest.json").unlink()
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.game_asset_problems()[0].startswith("Asset manifest unreadable: ")
    (seeded / "manifest.json").write_bytes(manifest)  # the pull or copy finished
    assert templates.game_asset_problems() == []

    def no_legacy_read(asset_id, quiet):
        raise AssertionError(f"{asset_id} was read the legacy way")

    monkeypatch.setattr(templates, "_read_game_asset", no_legacy_read)
    assert templates.load_game_asset(templates.PINNED_GAME_ASSETS[0]) is not None


def test_new_bytes_with_the_same_pixels_load_as_legacy_and_are_reported(capsys, seeded: Path):
    asset_id = templates.PINNED_GAME_ASSETS[0]
    path = seeded / "game" / f"{asset_id}.png"
    before = path.read_bytes()
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    cv2.imwrite(str(path), image, [cv2.IMWRITE_PNG_COMPRESSION, 0])
    assert path.read_bytes() != before
    assert np.array_equal(cv2.imread(str(path), cv2.IMREAD_UNCHANGED), image)
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.game_asset_problems()
    assert len(problems) == 1
    assert problems[0].startswith(f"Game asset {asset_id}: changed (")


@pytest.mark.parametrize("notice", sorted(PASS_NOTICES), ids=str)
def test_the_ok_buttons_catalog_score_is_what_the_matcher_reads_on_the_real_notice(notice: str):
    # The catalog's score for the OK button was not measured by find-sources (legacy never had a
    # crop of it) but on the pass notice itself. This keeps the number honest: the same sprite,
    # the same matcher, a real notice.
    catalog = tomllib.loads((ASSETS / "catalog.toml").read_text(encoding="utf-8"))
    entry = next(asset for asset in catalog["asset"] if asset["id"] == "ui.macro.btok_normal")
    sprite = cv2.imread(str(GAME / "ui.macro.btok_normal.png"), cv2.IMREAD_UNCHANGED)
    frame = cv2.imread(str(LIE_DETECTOR_FIXTURES / notice), cv2.IMREAD_COLOR)
    scores = np.nan_to_num(score_map(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), sprite), nan=-1.0, posinf=-1.0, neginf=-1.0)
    _, score, _, place = cv2.minMaxLoc(scores)
    assert place == PASS_NOTICES[notice]
    assert round(float(score), 4) == entry["score"]
    x, y = place
    height, width = sprite.shape[:2]
    opaque = sprite[..., 3] == OPAQUE
    assert opaque.sum() > 0.9 * opaque.size  # noqa: PLR2004 (2005 of 2158 pixels)
    assert np.array_equal(frame[y : y + height, x : x + width][opaque], sprite[..., :3][opaque])


@pytest.mark.parametrize("notice", sorted(PASS_NOTICES), ids=str)
def test_find_sources_finds_the_ok_button_in_a_crop_of_the_real_notice(notice: str, tmp_path: Path):
    # find-sources read 0.5549 here until it counted only the sprite's opaque pixels: it put the
    # 137 half-transparent edge pixels on black, where the game blends them over the notice.
    wz = tmp_path / "wz"
    for state, asset_id in (("normal", "ui.macro.btok_normal"), ("mouseOver", "ui.macro.btok_mouseover")):
        (wz / "UI/UIWindow2.img/Macro/btOK" / state).mkdir(parents=True)
        shutil.copyfile(GAME / f"{asset_id}.png", wz / "UI/UIWindow2.img/Macro/btOK" / state / "0.png")
    frame = cv2.imread(str(LIE_DETECTOR_FIXTURES / notice), cv2.IMREAD_COLOR)
    x, y = PASS_NOTICES[notice]
    height, width = cv2.imread(str(GAME / "ui.macro.btok_normal.png"), cv2.IMREAD_UNCHANGED).shape[:2]
    margin = 3
    cv2.imwrite(str(tmp_path / "ok.png"), frame[y - margin : y + height + margin, x - margin : x + width + margin])
    template = load_template(tmp_path / "ok.png")
    assert template is not None
    best = find_sources(template, iter_sprites(wz))[0]
    assert best.sprite.wz_path == "UI/UIWindow2.img/Macro/btOK/normal/0"
    assert best.offset == (margin, margin)
    assert best.score == pytest.approx(1.0)
    assert best.color_score == pytest.approx(1.0)
