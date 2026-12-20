"""Index of WZ sprites exported by ``tools/wzdump/wzexport.ps1``.

The export tree mirrors WZ node paths (``UI/Basic.img/BtOK/normal/0.png``).
Sizes are read from the PNG header only, so indexing ~65k files takes seconds
and pixels are loaded lazily for the few candidates that get scored.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
IHDR_SIZE_OFFSET = 16  # signature (8) + chunk length (4) + "IHDR" (4)
COLOR_TYPE_OFFSET = 25
PNG_RGBA = 6
PNG_GRAY_ALPHA = 4
ALPHA_VISIBLE = 16  # alpha below this counts as transparent
ALPHA_OPAQUE = 255  # only here does a screenshot show the sprite's own colour
GRAY_NDIM = 2  # single-channel image
BGRA_CHANNELS = 4


def has_alpha(img: np.ndarray) -> bool:
    """True for a 4-channel (BGRA) image."""
    return img.ndim == GRAY_NDIM + 1 and img.shape[2] == BGRA_CHANNELS


@dataclass(frozen=True)
class Sprite:
    """One exported sprite: where it lives on disk and in the WZ tree."""

    path: Path
    wz_path: str
    width: int
    height: int
    has_alpha: bool

    @property
    def area(self) -> int:
        """Pixel area."""
        return self.width * self.height


def read_png_header(path: Path) -> tuple[int, int, bool] | None:
    """(width, height, has_alpha) from the IHDR chunk, or None if not a PNG."""
    with path.open("rb") as handle:
        head = handle.read(COLOR_TYPE_OFFSET + 1)
    if len(head) <= COLOR_TYPE_OFFSET or not head.startswith(PNG_SIGNATURE):
        return None
    width, height = struct.unpack(">II", head[IHDR_SIZE_OFFSET : IHDR_SIZE_OFFSET + 8])
    color_type = head[COLOR_TYPE_OFFSET]
    return width, height, color_type in (PNG_RGBA, PNG_GRAY_ALPHA)


def wz_path_for(path: Path, root: Path) -> str:
    """``root/UI/Basic.img/BtOK/normal/0.png`` -> ``UI/Basic.img/BtOK/normal/0``."""
    return path.relative_to(root).with_suffix("").as_posix()


def iter_sprites(root: Path) -> Iterator[Sprite]:
    """Every PNG under ``root`` as a ``Sprite`` (header-only read)."""
    for path in root.rglob("*.png"):
        header = read_png_header(path)
        if header is None:
            continue
        width, height, has_alpha = header
        yield Sprite(path, wz_path_for(path, root), width, height, has_alpha)


def imread_any(path: Path, flags: int = cv2.IMREAD_UNCHANGED) -> np.ndarray | None:
    """``cv2.imread`` that also works for non-ASCII paths on Windows (WZ has Korean node names)."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, flags)


def load_bgr_and_mask(path: Path, *, min_alpha: int = ALPHA_VISIBLE) -> tuple[np.ndarray, np.ndarray] | None:
    """BGR pixels plus a uint8 mask: 255 where alpha is at least ``min_alpha``.

    Semi-transparent pixels are composited onto black first, matching how a
    faint overlay reads in a screenshot more closely than its raw colour.
    With ``min_alpha=ALPHA_OPAQUE`` the mask holds only the pixels the game
    draws as they are, whatever lies behind.
    """
    img = imread_any(path)
    if img is None:
        return None
    if img.ndim == GRAY_NDIM:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), np.full(img.shape, 255, np.uint8)
    if not has_alpha(img):
        return img, np.full(img.shape[:2], 255, np.uint8)
    alpha = img[..., 3].astype(np.float32) / 255.0
    bgr = (img[..., :3].astype(np.float32) * alpha[..., None]).astype(np.uint8)
    mask = np.where(img[..., 3] >= min_alpha, 255, 0).astype(np.uint8)
    return bgr, mask


def load_gray_and_mask(path: Path, *, min_alpha: int = ALPHA_VISIBLE) -> tuple[np.ndarray, np.ndarray] | None:
    """Grayscale pixels plus the mask (see ``load_bgr_and_mask``)."""
    loaded = load_bgr_and_mask(path, min_alpha=min_alpha)
    if loaded is None:
        return None
    bgr, mask = loaded
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), mask
