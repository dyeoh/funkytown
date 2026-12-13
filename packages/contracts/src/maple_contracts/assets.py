"""Asset manifest schema (ADR-0005).

UI templates and sprites are extracted directly from the game's WZ data
(``tools/wzdump``), never cut from screenshots. ``assets/catalog.toml`` maps
asset ids to WZ paths; extraction writes ``assets/manifest.json`` in this
schema so a game patch shows up as a reviewable diff.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from .common import Contract

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class AssetEntry(Contract):
    """One extracted image."""

    id: str  # e.g. "ui.cash_shop.close_button"
    wz_path: str  # e.g. "UI/UIWindow2.img/Macro/step1/backgrnd"
    file: str  # path relative to assets/
    sha256: Sha256
    width: int
    height: int
    origin: tuple[int, int] = (0, 0)  # WZ origin vector (anchor = top_left + origin)
    has_alpha: bool = True  # match with the alpha channel as a mask
    source: Literal["wz", "legacy_screenshot"] = "wz"  # screenshot only as a flagged fallback


class AssetManifest(Contract):
    """Everything extracted for one game version."""

    schema_version: Literal[1] = 1
    region: Literal["MSEA", "GMS", "KMS"] = "MSEA"
    game_version: str | None = None
    extracted_at: datetime
    extractor_sha: str | None = None
    entries: list[AssetEntry]

    def by_id(self) -> dict[str, AssetEntry]:
        """Index entries by id (ids must be unique)."""
        index: dict[str, AssetEntry] = {}
        for entry in self.entries:
            if entry.id in index:
                raise ValueError(f"duplicate asset id: {entry.id}")
            index[entry.id] = entry
        return index
