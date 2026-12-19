"""Extract catalogued assets into committed files + ``assets/manifest.json``.

For each catalog entry:

* ``wz`` / ``review``: copy the exported WZ sprite (with alpha) to
  ``assets/game/<id>.png`` and record its WZ origin from ``properties.tsv``.
  With ``pin_legacy`` the screenshot crop the legacy bot still loads is pinned
  too, by a second entry right after it: id ``<id>.legacy_crop`` (``crop_id``),
  ``source="legacy_screenshot"``, no WZ path.
* ``legacy_screenshot``: reference the existing screenshot crop, flagged
  ``source="legacy_screenshot"`` so it is visible in every review.

The manifest validates against ``maple_contracts.assets.AssetManifest``.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import cv2
from maple_contracts.assets import AssetEntry, AssetManifest

from .catalog import Entry
from .sprites import has_alpha, imread_any

GAME_DIR = "game"  # under assets/
CROP_SUFFIX = ".legacy_crop"  # the id of a second entry, the one that pins a wz entry's screenshot crop
VEC_PARTS = 2


def sha256(path: Path) -> str:
    """Hex sha256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def crop_id(asset_id: str) -> str:
    """The id of the entry that pins the screenshot crop of a ``wz`` or ``review`` entry: ``<id>.legacy_crop``."""
    return f"{asset_id}{CROP_SUFFIX}"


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
    ``ValueError`` when ``pin_legacy`` is set on an entry with no WZ sprite, or
    when two entries would share an id or a file, also in another letter case
    (Windows would take them for one file, and a lookup by file name would find
    only the first).
    """
    planned: list[Planned] = []
    for entry in entries:
        if entry.pin_legacy and not entry.pins_sprite:
            raise ValueError(f"{entry.id}: pin_legacy needs a wz or review entry with a wz_path")
        if entry.pins_sprite:
            planned.append(Planned(entry.id, entry, f"{GAME_DIR}/{entry.id}.png", sprite=True))
        else:
            planned.append(Planned(entry.id, entry, _crop_file(entry, assets_dir), sprite=False))
        if entry.pin_legacy:
            planned.append(Planned(crop_id(entry.id), entry, _crop_file(entry, assets_dir), sprite=False))
    _check_unique([p.id for p in planned], "id")
    _check_unique([p.file for p in planned], "file")
    return planned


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
