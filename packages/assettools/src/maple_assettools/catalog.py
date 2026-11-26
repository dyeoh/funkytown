"""Asset catalog (``assets/catalog.toml``): asset id -> WZ node, reviewed by humans.

``build_catalog`` turns a ``find-sources`` report into catalog entries with a
status that says how far each one has been verified:

    wz                 confident WZ source (structure + colour agree)
    review             plausible WZ source; a live in-game frame must confirm
                       which node/state the client actually shows
    legacy_screenshot  no WZ source found (rendered text, NPC art, skills not
                       exported yet): the screenshot crop stays as a flagged
                       fallback until a source is found

The catalog is the hand-edited source of truth; ``extract`` turns it into
committed images + ``assets/manifest.json`` (ADR-0005).
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any

import tomli_w

WZ_MIN_SCORE = 0.95
WZ_MIN_COLOR = 0.90
REVIEW_MIN_SCORE = 0.85
STATE_NAMES = ("normal", "mouseOver", "pressed", "disabled", "selected", "checked")


class Status(StrEnum):
    """How far an entry has been verified."""

    WZ = "wz"
    REVIEW = "review"
    LEGACY_SCREENSHOT = "legacy_screenshot"


@dataclass
class Entry:
    """One catalog entry."""

    id: str
    legacy: str
    status: Status
    wz_path: str | None = None
    score: float = 0.0
    color_score: float = 0.0
    alternates: list[str] = field(default_factory=list[str])
    note: str = ""


def asset_id(legacy_path: str) -> str:
    """``assets/ui/menu/cs.png`` -> ``ui.menu.cs`` (stable ids used by controllers)."""
    parts = PurePosixPath(legacy_path.replace("\\", "/")).with_suffix("").parts
    if parts and parts[0] == "assets":
        parts = parts[1:]
    return ".".join(p.replace("-", "_") for p in parts)


def classify(score: float, color: float) -> Status:
    """Initial status from the finder's scores (humans/live tests promote later)."""
    if score >= WZ_MIN_SCORE and color >= WZ_MIN_COLOR:
        return Status.WZ
    if score >= REVIEW_MIN_SCORE:
        return Status.REVIEW
    return Status.LEGACY_SCREENSHOT


def state_siblings(wz_path: str, candidates: list[dict[str, Any]]) -> list[str]:
    """Other candidates that are the same element in another UI state (normal/hover/...)."""
    parts = wz_path.split("/")
    state_index = next((i for i, p in enumerate(parts) if p in STATE_NAMES), None)
    siblings: list[str] = []
    for candidate in candidates:
        other = str(candidate["wz_path"])
        if other == wz_path:
            continue
        other_parts = other.split("/")
        same_shape = state_index is not None and len(other_parts) == len(parts)
        if same_shape and other_parts[:state_index] == parts[:state_index]:
            siblings.append(other)
    return siblings


def build_entry(legacy_path: str, candidates: list[dict[str, Any]], repo_root: Path) -> Entry:
    """Catalog entry for one legacy template from its ranked candidates."""
    legacy = Path(legacy_path).resolve().relative_to(repo_root.resolve()).as_posix()
    if not candidates:
        return Entry(asset_id(legacy), legacy, Status.LEGACY_SCREENSHOT, note="no size-compatible WZ sprite")
    best = candidates[0]
    score, color = float(best["score"]), float(best["color_score"])
    status = classify(score, color)
    wz_path = str(best["wz_path"]) if status is not Status.LEGACY_SCREENSHOT else None
    note = "" if wz_path else f"best WZ candidate too weak ({best['wz_path']} {score:.3f})"
    alternates = state_siblings(str(best["wz_path"]), candidates) if wz_path else []
    return Entry(asset_id(legacy), legacy, status, wz_path, round(score, 4), round(color, 4), alternates, note)


def build_catalog(report: dict[str, list[dict[str, Any]]], repo_root: Path) -> list[Entry]:
    """Entries for every template in a ``find-sources`` report, sorted by id."""
    entries = [build_entry(path, cands, repo_root) for path, cands in report.items()]
    return sorted(entries, key=lambda e: e.id)


def to_toml(entries: list[Entry]) -> str:
    """Serialise entries as ``[[asset]]`` tables (None fields omitted)."""
    rows: list[dict[str, Any]] = []
    for e in entries:
        row: dict[str, Any] = {"id": e.id, "status": e.status.value, "legacy": e.legacy}
        if e.wz_path:
            row |= {"wz_path": e.wz_path, "score": e.score, "color_score": e.color_score}
        if e.alternates:
            row["alternates"] = e.alternates
        if e.note:
            row["note"] = e.note
        rows.append(row)
    return tomli_w.dumps({"asset": rows})


def load_catalog(path: Path) -> list[Entry]:
    """Read ``assets/catalog.toml`` back into entries."""
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    entries: list[Entry] = []
    for row in data.get("asset", []):
        entries.append(
            Entry(
                id=row["id"],
                legacy=row["legacy"],
                status=Status(row["status"]),
                wz_path=row.get("wz_path"),
                score=float(row.get("score", 0.0)),
                color_score=float(row.get("color_score", 0.0)),
                alternates=list(row.get("alternates", [])),
                note=row.get("note", ""),
            )
        )
    return entries
