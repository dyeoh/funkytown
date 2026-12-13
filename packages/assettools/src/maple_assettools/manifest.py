"""Extract catalogued assets into committed files + ``assets/manifest.json``.

For each catalog entry:

* ``wz`` / ``review``: copy the exported WZ sprite (with alpha) to
  ``assets/game/<id>.png`` and record its WZ origin from ``properties.tsv``.
* ``legacy_screenshot``: reference the existing screenshot crop, flagged
  ``source="legacy_screenshot"`` so it is visible in every review.

The manifest validates against ``maple_contracts.assets.AssetManifest``.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import cv2
from maple_contracts.assets import AssetEntry, AssetManifest

from .catalog import Entry, Status
from .sprites import has_alpha, imread_any

GAME_DIR = "game"  # under assets/
VEC_PARTS = 2


def sha256(path: Path) -> str:
    """Hex sha256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def _entry_for(entry: Entry, assets_dir: Path, wz_root: Path, origins: dict[str, tuple[int, int]]) -> AssetEntry:
    if entry.status is Status.LEGACY_SCREENSHOT or not entry.wz_path:
        legacy = assets_dir.parent / entry.legacy
        img = imread_any(legacy)
        if img is None:
            raise FileNotFoundError(legacy)
        return AssetEntry(
            id=entry.id,
            wz_path="",
            file=legacy.relative_to(assets_dir).as_posix(),
            sha256=sha256(legacy),
            width=img.shape[1],
            height=img.shape[0],
            has_alpha=has_alpha(img),
            source="legacy_screenshot",
        )
    source = wz_root / f"{entry.wz_path}.png"
    target = assets_dir / GAME_DIR / f"{entry.id}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    img = imread_any(target, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise FileNotFoundError(source)
    return AssetEntry(
        id=entry.id,
        wz_path=entry.wz_path,
        file=target.relative_to(assets_dir).as_posix(),
        sha256=sha256(target),
        width=img.shape[1],
        height=img.shape[0],
        origin=origins.get(entry.wz_path, (0, 0)),
        has_alpha=has_alpha(img),
        source="wz",
    )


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
    origins = read_origins(wz_root / "properties.tsv")
    described = [_entry_for(e, assets_dir, wz_root, origins) for e in entries]
    prune_game_dir(assets_dir, {a.file for a in described})
    return AssetManifest(
        region="MSEA",
        game_version=game_version,
        extracted_at=datetime.now(UTC),
        extractor_sha=git_sha(assets_dir.parent),
        entries=described,
    )
