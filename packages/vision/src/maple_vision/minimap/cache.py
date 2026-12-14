"""The measured minimap box of each map, kept on disk so a map is measured once.

One JSON file per map in the store's folder, in the format the legacy bot
wrote (``mm_tl``, ``mm_br``, the client size, a detector version), with two
fields added: the border's outer box and the fingerprint of the finder
settings it was measured with. A file from another detector version, another
client size or other settings is not used; the map is measured again.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import cv2
from maple_core.logging import get_logger

from ..frames import Image
from .box import Box

log = get_logger(__name__)

# Raised whenever the finder changes so that boxes it measured before cannot be trusted.
# 5: docked at the left edge, two agreeing measurements (scenery had been cached).
DETECTOR_VERSION = 5
PICTURE_SUFFIX = "_minimap.png"
TEMPORARY_SUFFIX = ".tmp"
NOT_A_FILE_NAME = ("/", "\\", ":")  # on any platform: a key holding one of these is a path, not a name
ClientSize = tuple[int, int]  # width, height


class MapBoxStore:
    """Loads and saves one box per map key."""

    def __init__(self, folder: Path, settings_fingerprint: str = "") -> None:
        self._folder = folder
        self._fingerprint = settings_fingerprint

    def load(self, map_key: str | None, client_size: ClientSize) -> Box | None:
        """The box saved for ``map_key`` at this client size, or None if there is none that can be trusted."""
        path = self._path(map_key)
        if path is None or not path.exists():
            return None
        try:
            record = cast("dict[str, Any]", json.loads(path.read_text(encoding="utf-8")))
            reason = self._distrust(record, client_size)
            box = Box.from_corners(tuple(record["mm_tl"]), tuple(record["mm_br"]))
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):  # not a record at all
            log.warning("minimap.cache_unreadable", map_key=map_key)
            return None
        if reason is None and box.empty:
            reason = "empty_box"
        if reason is not None:
            log.info("minimap.cache_stale", map_key=map_key, reason=reason)
            return None
        return box

    def save(
        self,
        map_key: str | None,
        box: Box,
        client_size: ClientSize,
        *,
        border: Box | None = None,
        picture: Image | None = None,
    ) -> bool:
        """Save ``box`` for ``map_key``; True if it was written. A failure is logged, never raised."""
        path = self._path(map_key)
        if path is None:
            return False
        record: dict[str, object] = {
            "detector_version": DETECTOR_VERSION,
            "mm_tl": list(box.corners[0]),
            "mm_br": list(box.corners[1]),
            "window_width": client_size[0],
            "window_height": client_size[1],
            "settings": self._fingerprint,
        }
        if border is not None:
            record["border_box"] = [border.left, border.top, border.right, border.bottom]
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
            _replace(path, json.dumps(record, indent=2).encode())
            if picture is not None:
                _save_picture(path.with_name(f"{map_key}{PICTURE_SUFFIX}"), picture)
        except OSError:
            log.exception("minimap.cache_save_failed", map_key=map_key)
            return False
        log.info("minimap.cache_saved", map_key=map_key, width_px=box.width, height_px=box.height)
        return True

    def _path(self, map_key: str | None) -> Path | None:
        """The file for ``map_key``, or None for no key or one that is not a plain file name."""
        if not map_key or map_key in {".", ".."} or any(mark in map_key for mark in NOT_A_FILE_NAME):
            return None
        return self._folder / f"{map_key}.json"

    def _distrust(self, record: dict[str, Any], client_size: ClientSize) -> str | None:
        """Why a record cannot be used, or None if it can."""
        if record.get("detector_version") != DETECTOR_VERSION:
            return "detector_version"
        width, height = record.get("window_width"), record.get("window_height")
        if width and height and (width, height) != client_size:
            return "client_size"
        saved_with = record.get("settings")
        if saved_with and self._fingerprint and saved_with != self._fingerprint:
            return "finder_settings"
        return None


def _replace(path: Path, content: bytes) -> None:
    """Write ``content`` to ``path`` so that a reader never sees half a file."""
    temporary = path.with_name(path.name + TEMPORARY_SUFFIX)
    temporary.write_bytes(content)
    temporary.replace(path)


def _save_picture(path: Path, picture: Image) -> None:
    encoded, data = cv2.imencode(".png", picture)
    if encoded:
        _replace(path, data.tobytes())
