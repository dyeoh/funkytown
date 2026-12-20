"""The asset registry: images by asset id, checked against ``assets/manifest.json``.

The manifest (``maple_contracts.assets.AssetManifest``) pins every asset: its
file, sha256, width, height and whether it has an alpha channel. The registry
serves an image only when its file is the one pinned, so a missing or altered
asset is found when it is loaded, not when a match quietly fails in game.

``require`` checks a set of ids at once and names every problem. It is the
start-up check for the assets a component declares (ADR-0005: controllers
declare ``ASSETS``, roadmap R6).

Images are decoded as they are stored (``IMREAD_UNCHANGED``): a game sprite
keeps its alpha channel, which the matcher uses as a mask. Each ``load``
decodes the file again and returns a new array the caller owns.

A caller that matches in grayscale or in colour asks ``load`` for that
decoding (``Decode``). The file is checked as stored first, then decoded
again by OpenCV with that flag. Decoding with the flag is not the same as
converting the stored image: OpenCV's PNG and JPEG readers make the gray
themselves. On the legacy screenshot templates the two differ by up to 71
levels where a PNG carries gamma chunks (gAMA, sRGB), by one level of
rounding elsewhere, and by up to 12 on the one JPEG (measured 2026-12-20).

``entry_for_file`` finds the entry that pins a given file, for a caller that
knows its assets by file name rather than by id.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from pathlib import Path

import cv2
import numpy as np
from maple_contracts.assets import AssetEntry, AssetManifest

from ..frames import Image, as_image

MANIFEST_NAME = "manifest.json"
COLOUR_NDIM = 3  # height, width, channels
ALPHA_CHANNELS = 4
SHORT_HASH = 12  # characters of a sha256 shown in a problem


class Decode(IntEnum):
    """How ``load`` decodes a checked file: OpenCV's ``imread`` flag of the same name."""

    AS_STORED = cv2.IMREAD_UNCHANGED  # every channel the file has, alpha included
    GRAY = cv2.IMREAD_GRAYSCALE  # one channel, made by OpenCV's reader
    COLOUR = cv2.IMREAD_COLOR  # three channels, BGR, made by OpenCV's reader


class AssetFault(StrEnum):
    """What is wrong with an asset."""

    UNKNOWN = "unknown"  # the manifest has no entry with this id
    MISSING = "missing"  # the manifest names a file that is not there
    CHANGED = "changed"  # the file is not the one pinned: its sha256 differs
    SIZE = "size"  # the image's width, height or alpha channel differ from the manifest
    UNREADABLE = "unreadable"  # the file is there but is not an 8-bit image OpenCV can decode
    OUTSIDE = "outside"  # the manifest names a file outside the assets folder


@dataclass(frozen=True, slots=True)
class AssetProblem:
    """One thing wrong with one asset."""

    asset_id: str
    fault: AssetFault
    detail: str

    def __str__(self) -> str:
        return f"{self.asset_id}: {self.fault} ({self.detail})"


class AssetError(Exception):
    """One or more assets cannot be served. ``problems`` names each one."""

    def __init__(self, problems: Iterable[AssetProblem]) -> None:
        self.problems = tuple(problems)
        super().__init__("; ".join(str(problem) for problem in self.problems))


class AssetRegistry:
    """Images by asset id, from the files a manifest pins.

    Built with the assets folder and its manifest; ``from_dir`` reads the
    manifest from the folder. Files are read when asked for, never before.
    """

    def __init__(self, assets_dir: Path, manifest: AssetManifest) -> None:
        self._dir = assets_dir
        self._entries = manifest.by_id()
        self._by_file: dict[str, AssetEntry] = {}
        for entry in manifest.entries:
            self._by_file.setdefault(entry.file, entry)

    @classmethod
    def from_dir(cls, assets_dir: Path) -> AssetRegistry:
        """The registry of ``assets_dir/manifest.json``.

        Raises ``OSError`` when the manifest cannot be read and ``ValueError``
        when it is not a valid manifest (including a duplicate id).
        """
        manifest = AssetManifest.model_validate_json((assets_dir / MANIFEST_NAME).read_bytes())
        return cls(assets_dir, manifest)

    def __contains__(self, asset_id: object) -> bool:
        return asset_id in self._entries

    def entry(self, asset_id: str) -> AssetEntry:
        """The manifest entry of ``asset_id``; ``AssetError`` (unknown) if there is none."""
        entry = self._entries.get(asset_id)
        if entry is None:
            raise AssetError([AssetProblem(str(asset_id), AssetFault.UNKNOWN, "not in the manifest")])
        return entry

    def entry_for_file(self, file: str) -> AssetEntry | None:
        """The entry whose ``file`` is exactly ``file``, as the manifest writes it; None if there is none.

        No path is normalised: ``ui/a.png`` and ``UI/a.png`` or ``./ui/a.png``
        are different names here, whatever the file system makes of them. If
        two entries name the same file, the first in the manifest is given.
        """
        return self._by_file.get(file)

    def path(self, asset_id: str) -> Path:
        """Where the file of ``asset_id`` should be; ``AssetError`` (unknown) if it has no entry."""
        return self._dir / self.entry(asset_id).file

    def load(self, asset_id: str, *, decode: Decode = Decode.AS_STORED) -> Image:
        """The image of ``asset_id`` once its file has passed every check, decoded as ``decode`` says.

        The checks are made on the file as stored, whatever ``decode`` is.
        Raises ``AssetError`` with the one problem found: unknown id, a file
        outside the assets folder, missing file, changed file, wrong size or
        alpha, or a file that cannot be read or decoded.
        """
        entry = self.entry(asset_id)
        data = self._read(entry)
        digest = hashlib.sha256(data).hexdigest()
        if digest != entry.sha256:
            detail = f"sha256 {digest[:SHORT_HASH]}, pinned {entry.sha256[:SHORT_HASH]}"
            raise AssetError([AssetProblem(entry.id, AssetFault.CHANGED, detail)])
        image = _decode(entry, data, Decode.AS_STORED)
        _check_size(entry, image)
        if decode is Decode.AS_STORED:
            return image
        return _decode(entry, data, decode)

    def require(self, asset_ids: Iterable[str]) -> None:
        """Check every asset of ``asset_ids``; ``AssetError`` naming each one that fails.

        Each id is checked once, in the order given, by loading it as ``load``
        does. Nothing is kept: this is the start-up check, not a cache.
        """
        problems: list[AssetProblem] = []
        for asset_id in dict.fromkeys(asset_ids):
            try:
                self.load(asset_id)
            except AssetError as error:
                problems.extend(error.problems)
        if problems:
            raise AssetError(problems)

    def _read(self, entry: AssetEntry) -> bytes:
        path = self._inside(entry)
        try:
            return path.read_bytes()
        except (FileNotFoundError, NotADirectoryError):
            raise AssetError([AssetProblem(entry.id, AssetFault.MISSING, f"no file {entry.file}")]) from None
        except OSError as error:
            detail = f"{entry.file}: {type(error).__name__}"
            raise AssetError([AssetProblem(entry.id, AssetFault.UNREADABLE, detail)]) from None

    def _inside(self, entry: AssetEntry) -> Path:
        """The entry's file with links and ``..`` resolved, refused unless it lies in the assets folder.

        A null character is refused first: on Windows ``resolve`` cuts the name
        there, which would name another file.
        """
        if "\0" in entry.file:
            raise AssetError([AssetProblem(entry.id, AssetFault.UNREADABLE, f"{entry.file!r} has a null character")])
        try:
            root = self._dir.resolve()
            path = (self._dir / entry.file).resolve()
        except (OSError, ValueError, RuntimeError) as error:  # RuntimeError: a link loop (Python 3.11, 3.12)
            detail = f"{entry.file}: {type(error).__name__}"
            raise AssetError([AssetProblem(entry.id, AssetFault.UNREADABLE, detail)]) from None
        if not path.is_relative_to(root):
            raise AssetError([AssetProblem(entry.id, AssetFault.OUTSIDE, f"{entry.file} is not under {root}")])
        return path


def _decode(entry: AssetEntry, data: bytes, decode: Decode) -> Image:
    """The image in ``data``, decoded with ``decode``'s flag.

    OpenCV refuses some files by raising rather than returning None (an empty
    buffer, or a header over its pixel limit); both are unreadable here.
    """
    try:
        decoded = cv2.imdecode(np.frombuffer(data, np.uint8), int(decode)) if data else None
    except cv2.error:
        decoded = None
    if decoded is None:
        raise AssetError([AssetProblem(entry.id, AssetFault.UNREADABLE, f"{entry.file} does not decode")])
    if decoded.dtype != np.uint8:
        detail = f"{entry.file} has {decoded.dtype} pixels, not 8-bit"
        raise AssetError([AssetProblem(entry.id, AssetFault.UNREADABLE, detail)])
    return as_image(decoded)


def _check_size(entry: AssetEntry, image: Image) -> None:
    height, width = image.shape[:2]
    has_alpha = image.ndim == COLOUR_NDIM and image.shape[2] == ALPHA_CHANNELS
    if (width, height, has_alpha) == (entry.width, entry.height, entry.has_alpha):
        return
    detail = f"{width}x{height} alpha={has_alpha}, pinned {entry.width}x{entry.height} alpha={entry.has_alpha}"
    raise AssetError([AssetProblem(entry.id, AssetFault.SIZE, detail)])
