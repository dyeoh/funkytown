"""Parity: screenshot templates through ``maple_vision.assets.registry`` against the legacy loader.

The legacy side is ``legacy_templates_reference``, a frozen verbatim copy of ``load_template``
(``legacy-baseline``). The new side is today's ``src/common/templates.load_template``: the
adapter that serves a file the manifest pins, by the very name legacy reads, from the
``AssetRegistry`` decoded with legacy's flag, and reads anything else as legacy did.

Gate (R3, templates): for every template legacy loads, with the arguments it loads it with,
and for every picture under ``assets/`` and ``src/login/assets`` in grayscale and in colour,
the adapter returns what legacy returns: None for None, the same exception, otherwise an
array with the same type, shape, strides, flags and bytes, and the same lines printed.
Whenever the adapter does not serve from the registry it calls ``cv2.imread`` with exactly
legacy's path and flag, so OpenCV's own warnings (written by C++ code, not capturable in
step with Python's output) are the same too. With a missing file, a changed file, a size mismatch, an entry dropped
from the manifest, no manifest or an error in the registry, the adapter still returns what
legacy returns, and the start-up check names the fault.

What legacy loads is recorded, not listed by hand: a fresh process imports every legacy
module with ``cv2.imread`` watched (``legacy_template_reads``). The source is scanned for
reads the import does not reach.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_assettools.catalog import load_catalog
from maple_assettools.manifest import crop_id, plan
from maple_vision.assets.registry import AssetRegistry
from src.common import templates

from . import legacy_templates_reference as legacy
from .legacy_template_reads import legacy_modules
from .asset_cases import assert_same_image
from .test_asset_registry_parity import png_header

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"
LOGIN_ASSETS = ROOT / "src" / "login" / "assets"
LEGACY_CODE = (ROOT / "main.py", ROOT / "src", ROOT / "resources")
RECORD_TIMEOUT_S = 300
LOADER_READER = "src/common/templates.py:load_template"
GAME_READER = "src/common/templates.py:_read_game_asset"
LOADERS = {"load_template", "_load_pin_template", "_load_login_template"}
# Functions that call a loader and are not run at import: the two wrappers (their callers
# are), and reload_template, which nothing calls.
LOADERS_CALLED_BY = {"reload_template", "_load_pin_template", "_load_login_template"}
# cv2.imread calls that run after import, so the recording does not see them. None reads a
# file the manifest pins; each belongs to a later port.
LATER_READS = {
    "src/detection/violetta_tracker.py:load_sprite": "assets/game/ui.violetta.*.png, as stored (R4)",
    "src/modules/figure_solver.py:_result_sprite": "assets/game/ui.figure.success|fail.png, as stored (R4)",
    "src/modules/capture.py:__init__": "assets/game/map.minimap.user.png, as stored (R6)",
}
FLAGS = (True, False)  # grayscale, colour
# A screenshot crop that notifier.py reads with cv2.imread, never through load_template.
RUNE_CROP = "detection/minimap/rune.png"
# Pinned for the agent's watchers (2026-12-25), which load them through the registry. Legacy reads the
# same files with cv2.imread, and its start-up check does not cover them: legacy stays as it is.
PINNED_FOR_THE_AGENT = {
    "detection/lie_detector/room_of_truth_label.png",
    "detection/lie_detector/title_figure.png",
    "detection/lie_detector/title_violetta.png",
    RUNE_CROP,
}
# Names and flags a caller could pass that are not plain pinned names.
ODD_NAMES = (
    None,
    "",
    "ui",  # a folder
    "ui/",
    "catalog.toml",  # a file that is not a picture
    "manifest.json",
    "ui/dialog/does_not_exist.png",
    "UI/Dialog/Revive.png",  # another case: Windows finds the file, the manifest does not
    "ui/dialog/revive.PNG",
    "./ui/dialog/revive.png",
    "ui//dialog/revive.png",
    "ui\\dialog\\revive.png",
    "../assets/ui/dialog/revive.png",
    "ui/../ui/dialog/revive.png",
    "../../assets/ui/dialog/revive.png",
    "ui/dialog/revive.png ",
    " ui/dialog/revive.png",
    "ui/dialog/revive.png\0",
    "game/ui.macro.btok_normal.png",  # a pinned WZ sprite by its file name
    "ui/buttons/ok.png",  # a crop pinned by its second entry, ui.buttons.ok.legacy_crop; its WZ sprite is under game/
    "UI/Buttons/OK.png",  # the same crop in another case: Windows finds the file, the manifest does not
    "pin/game/KEY_A.png",
    "ui.buttons.ok.legacy_crop",  # a second entry's id, not a file
    "game/ui.buttons.ok.png",  # the sprite whose crop has a second entry, by its file name
    RUNE_CROP,
    "ui/dialog/lie_detector_passed_ok.png",  # the stale entry, gone from the manifest
    str(ASSETS / "ui" / "dialog" / "revive.png"),  # absolute
    b"ui/dialog/revive.png",
    ["ui/dialog/revive.png"],
)
ODD_GRAYSCALE = (None, 0, 1, "", "no", 2)


def outcome(load):
    """What a call gave: ("value", result) or ("raised", the exception's type)."""
    try:
        return "value", load()
    except Exception as error:  # noqa: BLE001 (any exception is part of what legacy does)
        return "raised", type(error)


IMREADS: list[tuple] = []  # (path, flag) of every cv2.imread call while ``watch_imread`` is on


def printed(capsys) -> str:
    """What Python printed since the last call."""
    return capsys.readouterr().out


def assert_same_load(capsys, assets_dir: Path, filename, **kwargs) -> None:
    """The adapter and legacy give the same value or exception, print the same, and read the same.

    The adapter calls cv2.imread as legacy does, or not at all when the registry served it.
    """
    printed(capsys)
    IMREADS.clear()
    old = outcome(lambda: legacy.load_template(str(assets_dir), filename, **kwargs))
    old_printed, old_reads = printed(capsys), list(IMREADS)
    IMREADS.clear()
    new = outcome(lambda: templates.load_template(filename, **kwargs))
    new_printed, new_reads = printed(capsys), list(IMREADS)
    assert new[0] == old[0], (filename, kwargs)
    if old[0] == "raised":
        assert new[1] is old[1]
    else:
        assert_same_image(new[1], old[1])
    assert new_printed == old_printed, (filename, kwargs)
    served = old[0] == "value" and old[1] is not None and new_reads == []
    assert new_reads == old_reads or served, (filename, kwargs, new_reads, old_reads)


def pictures() -> list[Path]:
    """Every picture under assets/ and src/login/assets."""
    found = [p for root in (ASSETS, LOGIN_ASSETS) for p in root.rglob("*") if p.suffix.lower() in (".png", ".jpg")]
    return sorted(found)


@pytest.fixture(autouse=True)
def fresh_registries():
    """Each test starts with no registry kept from another, and leaves none behind."""
    templates._REGISTRIES.clear()  # noqa: SLF001 (test isolation)
    yield
    templates._REGISTRIES.clear()  # noqa: SLF001


@pytest.fixture(autouse=True)
def watch_imread(monkeypatch):
    """Every cv2.imread call is noted in ``IMREADS`` (and still made)."""
    original = cv2.imread

    def watched(path, flags=cv2.IMREAD_COLOR):
        IMREADS.append((path, flags))
        return original(path, flags)

    monkeypatch.setattr(cv2, "imread", watched)
    IMREADS.clear()
    yield
    IMREADS.clear()


@pytest.fixture
def repo_assets(monkeypatch) -> Path:
    """The adapter on the repository's own assets folder, as the bot runs it."""
    monkeypatch.setattr(templates, "ASSETS_DIR", str(ASSETS))
    return ASSETS


@pytest.fixture(scope="module")
def recorded(tmp_path_factory) -> dict:
    """Every image read while a fresh process imports the legacy modules."""
    out = tmp_path_factory.mktemp("reads") / "reads.json"
    subprocess.run(  # noqa: S603 (this interpreter, a module of this repository)
        [sys.executable, "-m", "tests.parity.legacy_template_reads", str(out)],
        cwd=ROOT,
        check=True,
        timeout=RECORD_TIMEOUT_S,
        capture_output=True,
    )
    return json.loads(out.read_text(encoding="utf-8"))


def template_loads(recorded: dict) -> list[dict]:
    """The arguments of every load_template call recorded, in order."""
    return [read["args"] for read in recorded["reads"] if read["reader"] == LOADER_READER]


def shared_tree_files(recorded: dict) -> set[str]:
    """The names load_template read under assets/ (no base_dir)."""
    return {args["filename"] for args in template_loads(recorded) if not args["base_dir"]}


# --- what legacy loads ------------------------------------------------------------------------


class Sites(ast.NodeVisitor):
    """``file:function`` of every cv2.imread call and every loader call outside module level."""

    def __init__(self, where: str) -> None:
        self.where = where
        self.function = "<module>"
        self.imreads: set[str] = set()
        self.loader_calls: list[str] = []

    def visit_FunctionDef(self, node) -> None:  # noqa: N802 (ast's name)
        outer, self.function = self.function, node.name
        self.generic_visit(node)
        self.function = outer

    visit_AsyncFunctionDef = visit_FunctionDef  # noqa: N815 (ast's name)

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802 (ast's name)
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
        if name == "imread":
            self.imreads.add(f"{self.where}:{self.function}")
        if name in LOADERS:
            self.loader_calls.append(f"{self.where}:{self.function}:{node.lineno}")
        self.generic_visit(node)


def legacy_sites() -> dict[str, Sites]:
    sites = {}
    for root in LEGACY_CODE:
        for path in [root] if root.is_file() else sorted(root.rglob("*.py")):
            where = path.relative_to(ROOT).as_posix()
            visitor = Sites(where)
            visitor.visit(ast.parse(path.read_text(encoding="utf-8-sig")))
            sites[where] = visitor
    return sites


def test_the_recording_imports_every_module_that_reads_images(recorded: dict):
    reading = {where for where, s in legacy_sites().items() if s.imreads or s.loader_calls}
    failed = {name.replace(".", "/") + ".py" for name in recorded["failed"]}
    assert reading & failed == set()
    assert len(legacy_modules()) > 100  # noqa: PLR2004 (the recording found the legacy tree)


def test_every_imread_in_legacy_code_is_recorded_or_known_to_run_later(recorded: dict):
    in_source = set().union(*(s.imreads for s in legacy_sites().values()))
    seen = {read["reader"] for read in recorded["reads"]}
    assert seen <= in_source
    assert in_source - seen == set(LATER_READS)


def test_every_loader_call_runs_at_import():
    late = [
        call
        for s in legacy_sites().values()
        for call in s.loader_calls
        if call.split(":")[1] not in ("<module>", *LOADERS_CALLED_BY)
    ]
    assert late == []


def test_the_pinned_lists_name_exactly_the_pinned_files_legacy_reads(recorded: dict):
    registry = AssetRegistry.from_dir(ASSETS)
    through_loader = {name for name in shared_tree_files(recorded) if registry.entry_for_file(name)}
    assert through_loader == set(templates.PINNED_TEMPLATES)
    assert len(templates.PINNED_TEMPLATES) == len(set(templates.PINNED_TEMPLATES))
    direct = {
        read["file"].removeprefix("assets/")
        for read in recorded["reads"]
        if read["reader"] not in (LOADER_READER, GAME_READER) and read["file"].startswith("assets/")
    }
    pinned_direct = {name for name in direct if registry.entry_for_file(name)}
    checked_by_legacy = set(templates.PINNED_TEMPLATES_READ_DIRECTLY)
    assert pinned_direct - set(templates.PINNED_TEMPLATES) == checked_by_legacy | PINNED_FOR_THE_AGENT


def test_legacy_loads_templates_in_both_flags_and_from_the_login_folder(recorded: dict):
    loads = template_loads(recorded)
    assert {bool(args["grayscale"]) for args in loads} == {True, False}
    assert {args["base_dir"] for args in loads} == {None, "src/login/assets"}


# --- every template, as legacy loads it ---------------------------------------------------------


@pytest.mark.parametrize("quiet", [None, False, True], ids=["as-called", "loud", "quiet"])
def test_every_template_legacy_loads_is_the_same_array(capsys, recorded: dict, repo_assets: Path, quiet):
    loads = template_loads(recorded)
    assert len(loads) > 100  # noqa: PLR2004 (the pin keyboard alone tries 89 names)
    for args in loads:
        base_dir = str(ROOT / args["base_dir"]) if args["base_dir"] else args["base_dir"]
        kwargs = {"grayscale": args["grayscale"], "quiet": args["quiet"] if quiet is None else quiet}
        assert_same_load(capsys, repo_assets, args["filename"], base_dir=base_dir, **kwargs)


def test_the_pinned_templates_come_from_the_registry(monkeypatch, recorded: dict, repo_assets: Path):
    def no_imread(path, flags=cv2.IMREAD_COLOR):
        raise AssertionError(f"{path} was read the legacy way")

    monkeypatch.setattr(cv2, "imread", no_imread)
    for filename in templates.PINNED_TEMPLATES:
        for grayscale in FLAGS:
            image = templates.load_template(filename, grayscale=grayscale)
            assert image.ndim == (2 if grayscale else 3)


@pytest.mark.parametrize("grayscale", FLAGS, ids=["gray", "colour"])
def test_every_picture_loads_the_same_through_the_shared_tree(capsys, repo_assets: Path, grayscale: bool):
    files = pictures()
    assert len(files) > 200  # noqa: PLR2004 (134 templates, 75 sprites, the alerts, 2026-12-20)
    for path in files:
        if path.is_relative_to(ASSETS):
            assert_same_load(capsys, repo_assets, path.relative_to(ASSETS).as_posix(), grayscale=grayscale)
        else:
            name = path.relative_to(LOGIN_ASSETS).as_posix()  # not path.name: a file in a sub-folder must be found
            assert_same_load(capsys, repo_assets, name, grayscale=grayscale, base_dir=str(LOGIN_ASSETS))


@pytest.mark.parametrize("filename", ODD_NAMES, ids=repr)
def test_odd_names_load_as_legacy_loads_them(capsys, repo_assets: Path, filename):
    for grayscale in FLAGS:
        for quiet in (False, True):
            assert_same_load(capsys, repo_assets, filename, grayscale=grayscale, quiet=quiet)


@pytest.mark.parametrize("grayscale", ODD_GRAYSCALE, ids=repr)
def test_odd_flags_load_as_legacy_loads_them(capsys, repo_assets: Path, grayscale):
    for filename in templates.PINNED_TEMPLATES[:3]:
        assert_same_load(capsys, repo_assets, filename, grayscale=grayscale)


@pytest.mark.parametrize("base_dir", ["", None, str(ASSETS), str(ASSETS) + "/", "assets"], ids=repr)
def test_every_base_dir_loads_as_legacy(capsys, monkeypatch, repo_assets: Path, base_dir):
    monkeypatch.chdir(ROOT)  # "assets" is relative: without this both sides would find nothing and agree
    for filename in templates.PINNED_TEMPLATES[:3] + ("ui/buttons/ok.png", RUNE_CROP, "nothing.png"):
        assert_same_load(capsys, repo_assets, filename, base_dir=base_dir)


def test_reload_template_reloads_as_legacy(capsys, repo_assets: Path):
    for filename in (templates.PINNED_TEMPLATES[0], "ui/buttons/ok.png", RUNE_CROP, "nothing.png"):
        for grayscale in FLAGS:
            printed(capsys)
            old = legacy.reload_template(str(repo_assets), filename, grayscale=grayscale)
            old_printed = printed(capsys)
            new = templates.reload_template(filename, grayscale=grayscale)
            assert_same_image(new, old)
            assert printed(capsys) == old_printed


def test_the_same_template_twice_gives_two_arrays_as_legacy(repo_assets: Path):
    filename = templates.PINNED_TEMPLATES[0]
    first = templates.load_template(filename)
    second = templates.load_template(filename)
    assert first is not second
    assert not np.shares_memory(first, second)


def test_the_start_up_check_passes_on_the_repository(repo_assets: Path):
    assert templates.template_problems() == []
    assert templates.asset_problems() == []


# --- the second entries: crops of catalog entries that pin a WZ sprite -------------------------------


def test_every_template_legacy_loads_from_the_repository_is_pinned(recorded: dict):
    on_disk = {name for name in shared_tree_files(recorded) if isinstance(name, str) and (ASSETS / name).is_file()}
    assert on_disk == set(templates.PINNED_TEMPLATES)
    assert len(templates.PINNED_TEMPLATES) == 90  # noqa: PLR2004 (31 before 2026-12-20, then the other 58; the entry notice's, R4)


def test_each_pinned_template_is_pinned_as_a_screenshot_crop_under_the_id_the_rule_gives():
    registry = AssetRegistry.from_dir(ASSETS)
    catalog = {entry.legacy: entry for entry in load_catalog(ASSETS / "catalog.toml")}
    second_entries = 0
    for name in templates.PINNED_TEMPLATES + templates.PINNED_TEMPLATES_READ_DIRECTLY:
        entry = registry.entry_for_file(name)
        assert (entry.source, entry.wz_path, entry.origin) == ("legacy_screenshot", "", (0, 0))
        owner = catalog[f"assets/{name}"]
        if owner.pins_sprite:
            assert entry.id == crop_id(owner.id)
            assert registry.entry(owner.id).file == f"game/{owner.id}.png"
            second_entries += 1
        else:
            assert entry.id == owner.id
    assert second_entries == 53  # noqa: PLR2004 (50 wz, 3 review: the 36 PIN caps among them)


def test_the_committed_manifest_holds_exactly_the_entries_the_catalog_plans():
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    planned = plan(load_catalog(ASSETS / "catalog.toml"), ASSETS)
    entries = [(e["id"], e["file"], e["source"], e["wz_path"]) for e in manifest["entries"]]
    assert entries == [(p.id, p.file, p.source, p.wz_path) for p in planned]


def test_no_two_entries_name_one_file_in_any_case():
    # entry_for_file gives the first entry of a file, and Windows reads Ok.png for ok.png:
    # with every file named once, in one spelling, a name legacy reads finds one entry or none
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    files = [entry["file"] for entry in manifest["entries"]]
    ids = [entry["id"] for entry in manifest["entries"]]
    assert len({name.casefold() for name in files}) == len(files) == 175  # noqa: PLR2004 (110 + 58, 2026-12-20; + 1, R4; + 6, R6)
    assert len({name.casefold() for name in ids}) == len(ids)
    for name in files:
        assert spelled_on_disk(name) == name  # so a case-sensitive file system (CI) finds it too


def spelled_on_disk(name: str) -> str:
    """``name`` (relative to assets/) spelled as the folders and file are on disk, whatever the file system's case rule."""
    folder, parts = ASSETS, []
    for part in name.split("/"):
        matches = [path for path in folder.iterdir() if path.name.casefold() == part.casefold()]
        assert len(matches) == 1, f"{name}: {len(matches)} names like {part!r} in {folder}"
        folder = matches[0]
        parts.append(folder.name)
    return "/".join(parts)


# --- the grayscale question ---------------------------------------------------------------------


def converted(stored: np.ndarray, grayscale: bool) -> np.ndarray:
    """The stored image turned to gray or BGR by cvtColor, not by the file reader."""
    if stored.ndim == 2:  # noqa: PLR2004 (one channel)
        return stored if grayscale else cv2.cvtColor(stored, cv2.COLOR_GRAY2BGR)
    if stored.shape[2] == 4:  # noqa: PLR2004 (BGRA)
        return cv2.cvtColor(stored, cv2.COLOR_BGRA2GRAY if grayscale else cv2.COLOR_BGRA2BGR)
    return cv2.cvtColor(stored, cv2.COLOR_BGR2GRAY) if grayscale else stored


def test_converting_the_stored_image_would_not_give_legacys_gray():
    # Why the adapter decodes the checked bytes again with legacy's flag: the reader's gray
    # is not cvtColor's. Measured 2026-12-20: 88 of the 89 pinned templates differ in
    # gray, by up to 71 levels (the PNG reader applies the file's gamma chunks); in colour none does.
    registry = AssetRegistry.from_dir(ASSETS)
    differ = {True: 0, False: 0}
    for name in templates.PINNED_TEMPLATES:
        stored = registry.load(registry.entry_for_file(name).id)
        for grayscale in FLAGS:
            read = cv2.imread(str(ASSETS / name), 0 if grayscale else cv2.IMREAD_COLOR)
            differ[grayscale] += not np.array_equal(converted(stored, grayscale), read)
    assert differ[True] > 0
    assert differ[False] == 0


# --- seeded faults --------------------------------------------------------------------------------


CHECKED = templates.PINNED_TEMPLATES + templates.PINNED_TEMPLATES_READ_DIRECTLY


@pytest.fixture
def seeded(tmp_path: Path, monkeypatch) -> Path:
    """A copy of the pinned templates legacy uses and of their entries, with the adapter on it."""
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    files = set(CHECKED)
    manifest["entries"] = [e for e in manifest["entries"] if e["file"] in files]
    assert len(manifest["entries"]) == len(files)
    for name in files:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ASSETS / name, tmp_path / name)
    write_manifest(tmp_path, manifest)
    monkeypatch.setattr(templates, "ASSETS_DIR", str(tmp_path))
    return tmp_path


def write_manifest(assets_dir: Path, manifest: dict) -> None:
    (assets_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def edit_entry(assets_dir: Path, filename: str, **changes) -> None:
    manifest = json.loads((assets_dir / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["entries"]:
        if entry["file"] == filename:
            entry.update(changes)
    write_manifest(assets_dir, manifest)


def entry_id(filename: str) -> str:
    return AssetRegistry.from_dir(ASSETS).entry_for_file(filename).id


def assert_all_load_as_legacy(capsys, assets_dir: Path) -> None:
    for filename in (*CHECKED, RUNE_CROP):
        for grayscale in FLAGS:
            for quiet in (False, True):
                assert_same_load(capsys, assets_dir, filename, grayscale=grayscale, quiet=quiet)


def test_with_nothing_wrong_the_seeded_copy_passes(capsys, seeded: Path):
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.template_problems() == []


def test_a_missing_template_gives_none_and_the_legacy_warning(capsys, seeded: Path):
    filename = "ui/dialog/revive.png"
    (seeded / filename).unlink()
    printed(capsys)
    IMREADS.clear()
    assert templates.load_template(filename) is None
    assert printed(capsys) == f"[!] Warning: Failed to load template: {filename}\n"
    assert IMREADS == [(os.path.join(templates.ASSETS_DIR, filename), 0)]  # OpenCV's own warning comes from it
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.template_problems() == [f"Template ui.dialog.revive: missing (no file {filename})"]


def test_a_changed_template_is_still_served_as_legacy_and_reported(capsys, seeded: Path):
    filename = "ui/menu/equip.png"
    path = seeded / filename
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    image[0, 0, 0] ^= 1
    cv2.imwrite(str(path), image)
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.template_problems()
    assert len(problems) == 1
    assert problems[0].startswith("Template ui.menu.equip: changed (sha256 ")


def test_a_size_unlike_the_manifest_is_served_as_legacy_and_reported(capsys, seeded: Path):
    filename = "pin/key_q.png"
    edit_entry(seeded, filename, width=1)
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.template_problems()
    assert len(problems) == 1
    assert problems[0].startswith("Template pin.key_q: size (")


def test_an_alpha_unlike_the_manifest_is_served_as_legacy_and_reported(capsys, seeded: Path):
    filename = "ui/buttons/yes.png"  # pinned with alpha
    edit_entry(seeded, filename, has_alpha=False)
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.template_problems()[0].startswith("Template ui.buttons.yes: size (")


def test_a_template_dropped_from_the_manifest_loads_as_legacy_and_is_reported(capsys, seeded: Path):
    filename = "ui/storage/max_meso.png"
    manifest = json.loads((seeded / "manifest.json").read_text(encoding="utf-8"))
    manifest["entries"] = [e for e in manifest["entries"] if e["file"] != filename]
    write_manifest(seeded, manifest)
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.template_problems() == [f"Template {filename}: not in the manifest"]


def test_a_missing_crop_pinned_by_a_second_entry_gives_none_and_is_reported(capsys, seeded: Path):
    filename = "ui/buttons/ok.png"
    (seeded / filename).unlink()
    printed(capsys)
    assert templates.load_template(filename) is None
    assert printed(capsys) == f"[!] Warning: Failed to load template: {filename}\n"
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.template_problems() == [f"Template ui.buttons.ok.legacy_crop: missing (no file {filename})"]


def test_a_template_read_directly_is_checked_too(seeded: Path):
    filename = templates.PINNED_TEMPLATES_READ_DIRECTLY[0]
    (seeded / filename).unlink()
    assert templates.template_problems() == [f"Template {entry_id(filename)}: missing (no file {filename})"]


def test_every_fault_at_once_is_reported_line_by_line(capsys, seeded: Path):
    edit_entry(seeded, "ui/inventory/header.png", height=2)
    (seeded / "pin/header.png").unlink()
    assert_all_load_as_legacy(capsys, seeded)
    faults = [line.split(":")[1].split()[0] for line in templates.template_problems()]
    assert faults == ["missing", "size"]  # in the order of PINNED_TEMPLATES


def test_a_16_bit_template_is_read_as_legacy_and_reported(capsys, seeded: Path):
    filename = "ui/dialog/revive.png"
    cv2.imwrite(str(seeded / filename), np.full((29, 82, 3), 40000, np.uint16))
    data = (seeded / filename).read_bytes()
    edit_entry(seeded, filename, sha256=hashlib.sha256(data).hexdigest())
    assert templates.load_template(filename) is not None  # legacy's read makes it 8-bit
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.template_problems()[0].startswith("Template ui.dialog.revive: unreadable (")


def test_a_template_opencv_refuses_raises_as_legacy_and_is_reported(capsys, seeded: Path):
    filename = "ui/dialog/revive.png"
    data = png_header(100_000, 100_000)
    (seeded / filename).write_bytes(data)
    edit_entry(seeded, filename, sha256=hashlib.sha256(data).hexdigest())
    for grayscale in FLAGS:
        assert_same_load(capsys, seeded, filename, grayscale=grayscale)
    assert templates.template_problems()[0].startswith("Template ui.dialog.revive: unreadable (")


def test_new_bytes_with_the_same_pixels_load_as_legacy_and_are_reported(capsys, seeded: Path):
    filename = "ui/daily/scheduler_icon.png"
    path = seeded / filename
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    cv2.imwrite(str(path), image, [cv2.IMWRITE_PNG_COMPRESSION, 0])
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.template_problems()[0].startswith("Template ui.daily.scheduler_icon: changed (")


@pytest.mark.parametrize("text", [None, "", "{}", "not json"], ids=["absent", "empty", "no entries", "not json"])
def test_without_a_readable_manifest_every_template_loads_as_legacy(capsys, seeded: Path, text):
    (seeded / "manifest.json").unlink()
    if text is not None:
        (seeded / "manifest.json").write_text(text, encoding="utf-8")
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.template_problems()
    assert len(problems) == 1
    assert problems[0].startswith("Asset manifest unreadable: ")
    assert templates.asset_problems() == problems  # named once, by the game sprites' check


def test_an_unexpected_error_loading_leaves_every_template_as_legacy(capsys, seeded: Path, monkeypatch):
    def broken(_registry, _asset_id, **_kwargs):
        raise MemoryError

    monkeypatch.setattr(AssetRegistry, "load", broken)
    assert_all_load_as_legacy(capsys, seeded)
    problems = templates.template_problems()
    assert len(problems) == len(CHECKED)
    assert all(line.startswith("Asset registry error: MemoryError") for line in problems)


def test_an_unexpected_error_finding_the_entry_leaves_every_template_as_legacy(capsys, seeded: Path, monkeypatch):
    def broken(_registry, _file):
        raise RuntimeError("not foreseen")

    monkeypatch.setattr(AssetRegistry, "entry_for_file", broken)
    assert_all_load_as_legacy(capsys, seeded)
    assert templates.template_problems()[0] == "Asset registry error: RuntimeError: not foreseen"


def test_an_unexpected_error_building_the_registry_leaves_every_template_as_legacy(capsys, seeded: Path, monkeypatch):
    def broken(_cls, _assets_dir):
        raise RuntimeError("not foreseen")

    monkeypatch.setattr(AssetRegistry, "from_dir", classmethod(broken))
    assert_all_load_as_legacy(capsys, seeded)
    unreadable = ["Asset manifest unreadable: RuntimeError: not foreseen"]
    assert templates.template_problems() == unreadable
    assert templates.asset_problems() == unreadable


def test_the_start_up_check_reads_the_manifest_once(seeded: Path, monkeypatch):
    # A manifest that appears between two readings must not give "unreadable" and template lines together.
    built = []
    from_dir = AssetRegistry.from_dir

    def counted(assets_dir):
        built.append(assets_dir)
        return from_dir(assets_dir)

    monkeypatch.setattr(AssetRegistry, "from_dir", counted)
    (seeded / "manifest.json").unlink()  # a failed reading is not kept, so every asking reads again
    problems = templates.asset_problems()
    assert len(problems) == 1
    assert problems[0].startswith("Asset manifest unreadable: ")
    assert len(built) == 1


def test_a_manifest_that_appears_after_the_first_load_is_used(capsys, seeded: Path, monkeypatch):
    manifest = (seeded / "manifest.json").read_bytes()
    (seeded / "manifest.json").unlink()
    assert_all_load_as_legacy(capsys, seeded)
    (seeded / "manifest.json").write_bytes(manifest)  # the pull or copy finished
    assert templates.template_problems() == []

    def no_imread(path, flags=cv2.IMREAD_COLOR):
        raise AssertionError(f"{path} was read the legacy way")

    monkeypatch.setattr(cv2, "imread", no_imread)
    assert templates.load_template(templates.PINNED_TEMPLATES[0]) is not None


def test_a_pinned_name_under_another_folder_is_read_as_legacy(capsys, seeded: Path):
    # base_dir is another folder: legacy reads there, never the pinned file of that name
    other = seeded / "elsewhere"
    (other / "ui" / "dialog").mkdir(parents=True)
    cv2.imwrite(str(other / "ui" / "dialog" / "revive.png"), np.zeros((3, 4, 3), np.uint8))
    for grayscale in FLAGS:
        assert_same_load(capsys, seeded, "ui/dialog/revive.png", grayscale=grayscale, base_dir=str(other))
    assert templates.load_template("ui/dialog/revive.png", base_dir=str(other)).shape == (3, 4)
