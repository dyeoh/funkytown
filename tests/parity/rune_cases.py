"""The rune pictures and the comparison the parity tests and the live check share.

No pytest here: ``tests/live/solver/rune_check.py`` runs on a VM with plain Python.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from . import legacy_rune_reference as legacy

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "rune"
SCREENSHOTS = ROOT / "src" / "modules" / "docs" / "rune_screenshots"
FRAME_SHAPE = (768, 1366, 3)
RUNE_AREA = (slice(143, 371), slice(381, 957))  # legacy's _RUNE_Y1:_RUNE_Y2, _RUNE_X1:_RUNE_X2


def saved_pictures() -> dict[str, np.ndarray]:
    """Every rune picture in the repository: the service's crops, then the old full screenshots."""
    paths = sorted(FIXTURES.glob("*.png")) + sorted(SCREENSHOTS.glob("*.png"))
    pictures = {f"{path.parent.name}/{path.name}": cv2.imread(str(path)) for path in paths}
    assert all(picture is not None for picture in pictures.values())
    return pictures


def degenerate_pictures() -> dict[str, np.ndarray | None]:
    nan = np.full((228, 576, 3), 0.5, np.float32)
    nan[50:100, 100:300] = np.nan
    return {
        "none": None,
        "empty": np.zeros((0, 0, 3), np.uint8),
        "tiny": np.full((2, 2, 3), 200, np.uint8),
        "gray": np.zeros((228, 576), np.uint8),
        "four_channels": np.zeros((228, 576, 4), np.uint8),
        "nan_float32": nan,
        "black": np.zeros((228, 576, 3), np.uint8),
    }


def legacy_steps(model, picture):
    """Legacy's read, step by step, with its own network and settings (what RuneModel.read does)."""
    heads = legacy.forward(model._net, model._meta, picture)
    boxes, scores = legacy.decode(heads, model._meta)
    found = legacy.detect(boxes, scores, model._meta["conf"], model._meta["nms"])
    return heads, boxes, scores, found


def differences(name, legacy_model, network, picture) -> list[str]:
    """What differs between legacy and new on one picture; empty when they agree in every number."""
    legacy_read = legacy_model.read(picture)
    detections = network.inspect(picture)
    if detections is None:
        if legacy_read != [] or network.read(picture) != []:
            return [f"{name}: directions {legacy_read} / {network.read(picture)}"]
        return []
    heads, boxes, scores, found = legacy_steps(legacy_model, picture)
    problems = []
    if len(heads) != len(detections.heads) or not all(
        np.array_equal(a, b, equal_nan=True) for a, b in zip(heads, detections.heads, strict=False)
    ):
        problems.append(f"{name}: raw outputs differ")
    if not np.array_equal(boxes, detections.boxes, equal_nan=True):
        problems.append(f"{name}: boxes differ")
    if not np.array_equal(scores, detections.scores, equal_nan=True):
        problems.append(f"{name}: scores differ")
    if not same_arrows(found, detections.found):
        problems.append(f"{name}: arrows {found} / {detections.found}")
    if legacy_read != list(detections.directions) or legacy_read != network.read(picture):
        problems.append(f"{name}: directions {legacy_read} / {list(detections.directions)}")
    return problems


def same_arrows(legacy_found, new_found) -> bool:
    """The same arrows in the same order; NaN equals NaN (a NaN in rune.json can put NaN in a box)."""
    if len(legacy_found) != len(new_found):
        return False
    if not legacy_found:
        return True
    same_types = all(type(a) is type(b) for x, y in zip(legacy_found, new_found) for a, b in zip(x, y))
    return same_types and np.array_equal(np.array(legacy_found), np.array(new_found), equal_nan=True)
