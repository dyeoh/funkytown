"""Extract catalogued assets into committed files + ``assets/manifest.json``.

For each catalog entry:

* ``wz`` / ``review``: copy the exported WZ sprite (with alpha) to
  ``assets/game/<id>.png`` and record its WZ origin from ``properties.tsv``.
  With ``pin_legacy`` the screenshot crop the legacy bot still loads is pinned
  too, by a second entry right after it: id ``<id>.legacy_crop`` (``crop_id``),
  ``source="legacy_screenshot"``, no WZ path.
* ``legacy_screenshot``: reference the existing screenshot crop, flagged
  ``source="legacy_screenshot"`` so it is visible in every review.

``build_manifest`` rebuilds the whole manifest (``maple-assets extract``).
``add_missing`` adds the entries the manifest lacks and changes nothing else
(``maple-assets extract --add-only``).

The manifest validates against ``maple_contracts.assets.AssetManifest``.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import cv2
from maple_contracts.assets import AssetEntry, AssetManifest

from .catalog import Entry
from .sprites import has_alpha, imread_any

GAME_DIR = "game"  # under assets/
MANIFEST_NAME = "manifest.json"  # under assets/
CROP_SUFFIX = ".legacy_crop"  # the id of a second entry, the one that pins a wz entry's screenshot crop
VEC_PARTS = 2
SHORT_HASH = 12  # characters of a sha256 shown in a problem


def sha256(path: Path) -> str:
    """Hex sha256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def crop_id(asset_id: str) -> str:
    """The id of the entry that pins the screenshot crop of a ``wz`` or ``review`` entry: ``<id>.legacy_crop``."""
    return f"{asset_id}{CROP_SUFFIX}"


def serialise(manifest: AssetManifest) -> str:
    """The manifest as ``extract`` writes it: indented JSON, LF line ends, a final newline."""
    return manifest.model_dump_json(indent=2) + "\n"


def write_manifest(target: Path, manifest: AssetManifest) -> None:
    """Put the manifest at ``target`` in one step: a write that fails leaves the old file whole.

    The text goes to a file beside ``target`` first, which then takes its place.
    """
    beside = target.with_name(f"{target.name}.tmp")
    try:
        beside.write_text(serialise(manifest), encoding="utf-8", newline="\n")
        beside.replace(target)
    except OSError:
        beside.unlink(missing_ok=True)
        raise


def remove_files(paths: Iterable[Path]) -> None:
    """Delete files this run made, to take back a half-done addition."""
    for path in paths:
        path.unlink(missing_ok=True)


def spelled_as_on_disk(assets_dir: Path, file: str) -> bool:
    """True when every part of ``file`` (relative to assets/) is spelled as its folder lists it.

    Windows opens a file under another letter case too; the manifest must hold
    the spelling on disk, or a case-sensitive file system (CI) does not find it.
    """
    folder = assets_dir
    for part in file.split("/"):
        if not folder.is_dir() or part not in {path.name for path in folder.iterdir()}:
            return False
        folder = folder / part
    return True


def read_origins(properties_tsv: Path) -> dict[str, tuple[int, int]]:
    """WZ ``origin`` vectors keyed by sprite path (``UI/Basic.img/BtOK/normal/0``)."""
    origins: dict[str, tuple[int, int]] = {}
    if not properties_tsv.exists():
        return origins
    for line in properties_tsv.read_text(encoding="utf-8-sig").splitlines():
        cols = line.split("\t")
        if len(cols) < 3 or cols[1] != "vec" or not cols[0].endswith("\\origin"):  # noqa: PLR2004
            continue
        xy = cols[2].split(",")
        if len(xy) == VEC_PARTS:
            key = cols[0][: -len("\\origin")].replace("\\", "/")
            origins[key] = (int(xy[0]), int(xy[1]))
    return origins


def git_sha(repo_root: Path) -> str | None:
    """Short HEAD sha of the extractor's repo (provenance), or None outside git."""
    try:
        out = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
            ["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"],  # noqa: S607 (git from PATH)
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


@dataclass(frozen=True)
class Planned:
    """One manifest entry the catalog asks for: a WZ sprite or a screenshot crop."""

    id: str
    entry: Entry  # the catalog entry it comes from
    file: str  # relative to assets/, as the manifest writes it
    sprite: bool  # True: the WZ sprite under assets/game; False: the screenshot crop

    @property
    def wz_path(self) -> str:
        """The WZ path the manifest records: the catalog's for a sprite, empty for a crop."""
        if self.sprite and self.entry.wz_path:
            return self.entry.wz_path
        return ""

    @property
    def source(self) -> Literal["wz", "legacy_screenshot"]:
        """``wz`` for a sprite, ``legacy_screenshot`` for a crop."""
        if self.sprite:
            return "wz"
        return "legacy_screenshot"


def plan(entries: list[Entry], assets_dir: Path) -> list[Planned]:
    """The manifest entries the catalog asks for, in manifest order.

    Each catalog entry gives one, and a ``wz`` or ``review`` entry with
    ``pin_legacy`` a second one for its crop, right after it. Raises
    ``ValueError`` when ``pin_legacy`` is set on an entry with no WZ sprite,
    when an id or a file is not a plain name under assets/ (a ``..`` would name
    one file two ways, or a file outside), or when two entries would share an
    id or a file, also in another letter case (Windows would take them for one
    file, and a lookup by file name would find only the first).
    """
    planned: list[Planned] = []
    for entry in entries:
        if entry.pin_legacy and not entry.pins_sprite:
            raise ValueError(f"{entry.id}: pin_legacy needs a wz or review entry with a wz_path")
        if not entry.id or "/" in entry.id or "\\" in entry.id:
            raise ValueError(f"{entry.id!r}: an id is one file name under assets/game, with no folder in it")
        if entry.pins_sprite:
            planned.append(Planned(entry.id, entry, f"{GAME_DIR}/{entry.id}.png", sprite=True))
        else:
            planned.append(Planned(entry.id, entry, _crop_file(entry, assets_dir), sprite=False))
        if entry.pin_legacy:
            planned.append(Planned(crop_id(entry.id), entry, _crop_file(entry, assets_dir), sprite=False))
    for item in planned:
        _check_plain(item)
    _check_unique([p.id for p in planned], "id")
    _check_unique([p.file for p in planned], "file")
    return planned


def _check_plain(item: Planned) -> None:
    """``ValueError`` unless the file is named one way only: folders and a name, with ``/`` between."""
    parts = item.file.split("/")
    if "\\" in item.file or any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"{item.id}: {item.file!r} is not a plain path under assets/")


def _crop_file(entry: Entry, assets_dir: Path) -> str:
    """The catalog's ``legacy`` path (relative to the repository) relative to the assets folder."""
    return (assets_dir.parent / entry.legacy).relative_to(assets_dir).as_posix()


def _check_unique(names: list[str], what: str) -> None:
    seen: dict[str, str] = {}
    for name in names:
        key = name.casefold()
        if key in seen:
            raise ValueError(f"two manifest entries would have the {what} {seen[key]!r} and {name!r}")
        seen[key] = name


@dataclass(frozen=True)
class FileFacts:
    """What the manifest records about one image file."""

    sha256: str
    width: int
    height: int
    has_alpha: bool


def file_facts(path: Path) -> FileFacts:
    """The sha256, size and alpha of an image as stored; ``FileNotFoundError`` if it cannot be read."""
    img = imread_any(path, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise FileNotFoundError(path)
    return FileFacts(sha256(path), img.shape[1], img.shape[0], has_alpha(img))


def _described(item: Planned, facts: FileFacts, origin: tuple[int, int]) -> AssetEntry:
    return AssetEntry(
        id=item.id,
        wz_path=item.wz_path,
        file=item.file,
        sha256=facts.sha256,
        width=facts.width,
        height=facts.height,
        origin=origin,
        has_alpha=facts.has_alpha,
        source=item.source,
    )


def _entry_for(item: Planned, assets_dir: Path, wz_root: Path, origins: dict[str, tuple[int, int]]) -> AssetEntry:
    """Describe one planned entry; a sprite is copied from the export into ``assets/game`` first."""
    if not item.sprite:
        return _described(item, file_facts(assets_dir / item.file), (0, 0))
    source = wz_root / f"{item.wz_path}.png"
    target = assets_dir / item.file
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    try:
        facts = file_facts(target)
    except FileNotFoundError:
        raise FileNotFoundError(source) from None
    return _described(item, facts, origins.get(item.wz_path, (0, 0)))


def prune_game_dir(assets_dir: Path, keep: set[str]) -> list[Path]:
    """Delete ``assets/game`` sprites no manifest entry points at.

    For example an entry demoted to legacy_screenshot. Returns the removed files.
    """
    game = assets_dir / GAME_DIR
    if not game.is_dir():
        return []
    stale = [p for p in game.glob("*.png") if p.relative_to(assets_dir).as_posix() not in keep]
    for path in stale:
        path.unlink()
    return stale


def build_manifest(entries: list[Entry], assets_dir: Path, wz_root: Path, game_version: str | None) -> AssetManifest:
    """Copy WZ sprites into ``assets/game``, drop stale ones, and describe every entry."""
    planned = plan(entries, assets_dir)
    origins = read_origins(wz_root / "properties.tsv")
    described = [_entry_for(p, assets_dir, wz_root, origins) for p in planned]
    prune_game_dir(assets_dir, {a.file for a in described})
    return AssetManifest(
        region="MSEA",
        game_version=game_version,
        extracted_at=datetime.now(UTC),
        extractor_sha=git_sha(assets_dir.parent),
        entries=described,
    )


# --- add-only --------------------------------------------------------------------------------


def read_manifest(path: Path) -> AssetManifest:
    """The manifest at ``path``, which must be exactly as ``serialise`` writes it (CRLF line ends aside).

    Raises ``ValueError`` otherwise: rewriting a manifest that was edited into
    another form would change the bytes of entries that did not change.
    """
    text = path.read_text(encoding="utf-8")  # universal newlines: a CRLF checkout reads as LF
    manifest = AssetManifest.model_validate_json(text)
    if serialise(manifest) != text:
        raise ValueError(f"{path} is not in the form extract writes; run the full extract")
    return manifest


@dataclass(frozen=True)
class Addition:
    """What ``add_missing`` did: the new entries, or the problems that stopped it."""

    manifest: AssetManifest  # with the new entries in place; the one given when nothing was added
    added: list[AssetEntry] = field(default_factory=list[AssetEntry])
    problems: list[str] = field(default_factory=list[str])
    # the sprites this run copied into assets/game: to delete if the manifest cannot be written
    created: list[Path] = field(default_factory=list[Path])


@dataclass(frozen=True)
class _Pending:
    """A new entry, described, and the sprite to copy for it (None for a crop, or a sprite already there)."""

    entry: AssetEntry
    copy_from: Path | None


def add_missing(entries: list[Entry], assets_dir: Path, wz_root: Path, current: AssetManifest) -> Addition:
    """Add the entries the catalog asks for and ``current`` lacks; change nothing else.

    Every entry already in ``current`` stays as it is, in its place; a new one
    goes right after the entry that comes before it in catalog order. The
    header (game version, extraction time, extractor sha) is kept: it says
    when the WZ sprites were extracted. Nothing under ``assets/game`` is
    changed or deleted; the only file written there is the sprite of a new
    ``wz`` or ``review`` entry, copied from the export at ``wz_root``, which is
    read for nothing else. When the export lacks a sprite a new entry needs,
    when an entry already there no longer matches its file or the catalog, or
    when the manifest has an entry the catalog does not ask for, nothing is
    written and ``problems`` names each one. A sprite that cannot be copied
    is a problem too, and the sprites copied before it are deleted again.

    Raises ``ValueError`` when the catalog or the manifest is not usable at all
    (``plan``, a manifest with one id twice); nothing is written then either.
    """
    planned = plan(entries, assets_dir)
    have = current.by_id()
    problems = _existing_problems(have, planned, assets_dir)
    pending, new_problems = _new_entries([p for p in planned if p.id not in have], assets_dir, wz_root)
    problems += new_problems
    if problems:
        return Addition(current, problems=problems)
    created, problems = _copy_sprites(pending, assets_dir)
    if problems:
        return Addition(current, problems=problems)
    added = [item.entry for item in pending]
    merged = _merged(current.entries, planned, {entry.id: entry for entry in added})
    return Addition(current.model_copy(update={"entries": merged}), added=added, created=created)


def _copy_sprites(pending: list[_Pending], assets_dir: Path) -> tuple[list[Path], list[str]]:
    """Copy each new sprite into ``assets/game``: the files made, or none of them and the problem."""
    created: list[Path] = []
    for item in pending:
        if item.copy_from is None:
            continue
        target = assets_dir / item.entry.file
        try:
            copy_new(item.copy_from, target, item.entry.sha256)
        except OSError as error:
            remove_files(created)
            return [], [f"{item.entry.id}: {item.entry.file} not copied: {error}"]
        created.append(target)
    return created, []


def copy_new(source: Path, target: Path, expected_sha256: str) -> None:
    """Write the bytes of ``source`` to ``target``, a file that must not be there yet.

    The bytes are read once and must have ``expected_sha256``, the hash the
    entry was described with: the export may have changed since. ``OSError``
    otherwise, and when ``target`` exists (it is left as it is) or cannot be
    written (what was written of it is deleted).
    """
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise OSError(f"{source} changed while it was being added")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as out:  # "x": never over a file that is there
            out.write(data)
    except FileExistsError:
        raise
    except OSError:
        target.unlink(missing_ok=True)
        raise


class _NotAddableError(Exception):
    """A new entry that cannot be described."""


def _existing_problems(have: dict[str, AssetEntry], planned: list[Planned], assets_dir: Path) -> list[str]:
    """What is wrong with the entries already in the manifest: one not asked for, or one unlike its file."""
    asked = {item.id for item in planned}
    orphans = [asset_id for asset_id in have if asset_id not in asked]
    problems = [f"{asset_id}: in the manifest, not asked for by the catalog" for asset_id in orphans]
    for item in planned:
        if item.id in have:
            problems += _entry_problems(have[item.id], item, assets_dir)
    return problems


def _new_entries(new: list[Planned], assets_dir: Path, wz_root: Path) -> tuple[list[_Pending], list[str]]:
    """The new entries described, and a problem for each that cannot be; the export is read only for a sprite."""
    origins = read_origins(wz_root / "properties.tsv") if any(item.sprite for item in new) else {}
    pending: list[_Pending] = []
    problems: list[str] = []
    for item in new:
        try:
            pending.append(_pending(item, assets_dir, wz_root, origins))
        except _NotAddableError as error:
            problems.append(f"{item.id}: {error}")
    return pending, problems


def _entry_problems(entry: AssetEntry, item: Planned, assets_dir: Path) -> list[str]:
    """How an entry already in the manifest differs from the catalog and its file; empty when it does not."""
    expected = {"file": item.file, "wz_path": item.wz_path, "source": item.source}
    actual = {"file": entry.file, "wz_path": entry.wz_path, "source": entry.source}
    problems = [
        f"{entry.id}: {key} is {actual[key]!r} in the manifest, {expected[key]!r} by the catalog"
        for key in expected
        if actual[key] != expected[key]
    ]
    try:
        facts = file_facts(assets_dir / entry.file)
    except FileNotFoundError:
        return [*problems, f"{entry.id}: no readable file {entry.file}"]
    if not spelled_as_on_disk(assets_dir, entry.file):
        problems.append(f"{entry.id}: {entry.file} is spelled in another letter case on disk")
    pinned = FileFacts(entry.sha256, entry.width, entry.height, entry.has_alpha)
    if facts != pinned:
        problems.append(f"{entry.id}: {entry.file} no longer matches its entry ({_difference(facts, pinned)})")
    return problems


def _difference(facts: FileFacts, pinned: FileFacts) -> str:
    if facts.sha256 != pinned.sha256:
        return f"sha256 {facts.sha256[:SHORT_HASH]}, pinned {pinned.sha256[:SHORT_HASH]}"
    found = f"{facts.width}x{facts.height} alpha={facts.has_alpha}"
    return f"{found}, pinned {pinned.width}x{pinned.height} alpha={pinned.has_alpha}"


def _pending(item: Planned, assets_dir: Path, wz_root: Path, origins: dict[str, tuple[int, int]]) -> _Pending:
    """Describe a new entry without writing anything; ``_NotAddableError`` says why it cannot be."""
    if not item.sprite:
        return _Pending(_described(item, _crop_facts(item, assets_dir), (0, 0)), None)
    source = wz_root / f"{item.wz_path}.png"
    try:
        facts = file_facts(source)
    except FileNotFoundError:
        raise _NotAddableError(f"needs the WZ export: no readable {source}") from None
    entry = _described(item, facts, origins.get(item.wz_path, (0, 0)))
    target = assets_dir / item.file
    if not target.exists():
        return _Pending(entry, source)
    if not target.is_file() or sha256(target) != facts.sha256:
        raise _NotAddableError(f"{item.file} is there already and differs from the export's {item.wz_path}")
    if not spelled_as_on_disk(assets_dir, item.file):
        raise _NotAddableError(f"{item.file} is spelled in another letter case on disk")
    return _Pending(entry, None)


def _crop_facts(item: Planned, assets_dir: Path) -> FileFacts:
    """What the manifest records about a new entry's screenshot crop; ``_NotAddableError`` when it has none."""
    try:
        facts = file_facts(assets_dir / item.file)
    except FileNotFoundError:
        raise _NotAddableError(f"no readable screenshot crop {item.file}") from None
    if not spelled_as_on_disk(assets_dir, item.file):
        raise _NotAddableError(f"{item.file} is spelled in another letter case on disk")
    return facts


def _merged(entries: list[AssetEntry], planned: list[Planned], new: dict[str, AssetEntry]) -> list[AssetEntry]:
    """``entries`` as they are, each new entry inserted right after its predecessor in catalog order."""
    merged = list(entries)
    previous: str | None = None
    for item in planned:
        if item.id in new:
            at = 0 if previous is None else _index(merged, previous) + 1
            merged.insert(at, new[item.id])
        previous = item.id
    return merged


def _index(entries: list[AssetEntry], asset_id: str) -> int:
    return next(i for i, entry in enumerate(entries) if entry.id == asset_id)
