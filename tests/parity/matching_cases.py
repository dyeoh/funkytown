"""What the matching parity tests and the live check compare, on any frame.

Each side is a module with the legacy matching functions: ``legacy_matching_reference``
(the frozen legacy code) or ``src.common.utils`` (the adapter over ``maple_vision.matching``).
A check calls one side the way a legacy caller does and returns what it got. Two sides
agree when every check gives the same values of the same types.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType, SimpleNamespace

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"
GAME_SPRITES = ASSETS / "game"  # BGRA sprites from the WZ data; legacy loads these with their alpha
LOGIN_ASSETS = ROOT / "src" / "login" / "assets"
SKIPPED_ASSET_FOLDERS = ("app", "models")  # the window icon and model files are not templates
IMAGE_SUFFIXES = (".png", ".jpg")
BGRA_CHANNELS = 4
MAX_PASSING = 400  # places over a chosen threshold; keeps the legacy suppression loop short

# The checks the legacy Notifier and location code run on every frame, with their thresholds
# (src/common/templates.py Thresholds, src/modules/notifier.py, src/game/location.py).
REVIVE, MENU_ICON, END_CHAT, UNABLE_CC, DEFAULT = 0.75, 0.90, 0.75, 0.50, 0.80
HASH_MAX_DISTANCE = 12
WATCHED = {
    "revive": "ui/dialog/revive.png",
    "menu_icon": "ui/game/quickslot/menu_icon.png",
    "end_chat": "ui/dialog/end_chat.png",
    "unable_cc": "ui/dialog/unable_cc.png",
    "town_quick_move": "ui/town/quick_move.png",
    "world_map_icon": "ui/navigation/world_map_icon.png",
    "exposed": "detection/status/exposed.png",
}
SPRITES = ("ui.dialog.end_chat", "ui.menu.cs", "ui.navigation.world_map_icon", "ui.macro.btok_normal", "ui.buttons.ok")


def client(scale: tuple[float, float] | None) -> SimpleNamespace | None:
    """A stand-in for the legacy capture whose window has ``scale``; None for no capture."""
    if scale is None:
        return None
    return SimpleNamespace(window={"scale_x": scale[0], "scale_y": scale[1], "left": 0, "top": 0})


def load_template(path: Path) -> np.ndarray | None:
    """A template as the legacy bot loads it: a game sprite with its alpha, anything else in grayscale."""
    if path.is_relative_to(GAME_SPRITES):  # as load_game_asset: anything under assets/game, with alpha
        return cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    return cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)


def all_templates() -> dict[str, np.ndarray]:
    """Every template image of the repository that the legacy matcher accepts, by path."""
    paths = [p for p in sorted(ASSETS.rglob("*")) if p.suffix.lower() in IMAGE_SUFFIXES]
    paths = [p for p in paths if p.relative_to(ASSETS).parts[0] not in SKIPPED_ASSET_FOLDERS]
    paths += sorted(LOGIN_ASSETS.glob("*.png"))
    templates = {}
    for path in paths:
        template = load_template(path)
        if template is None or (template.ndim == 3 and template.shape[2] != BGRA_CHANNELS):
            continue  # a BGR sprite without alpha: neither side can match it (tested on its own)
        templates[str(path.relative_to(ROOT))] = template
    return templates


def watched_templates() -> dict[str, np.ndarray]:
    """The templates of the per-frame checks, plus a few game sprites."""
    templates = {name: load_template(ASSETS / path) for name, path in WATCHED.items()}
    for sprite in SPRITES:
        templates[sprite] = load_template(GAME_SPRITES / f"{sprite}.png")
    return {name: template for name, template in templates.items() if template is not None}


def typed(result: object) -> object:
    """``result`` with the type of every number and container kept, so 3 and 3.0, and a list and a tuple, differ."""
    if isinstance(result, (list, tuple)):
        return (type(result).__name__, [typed(item) for item in result])
    if isinstance(result, np.ndarray):
        return ("ndarray", result.dtype.str, result.shape, result.tobytes())
    return (type(result).__name__, result)


def threshold_near_best(side: ModuleType, gray: np.ndarray, template: np.ndarray, margin: float) -> float | None:
    """A threshold ``margin`` under the template's best score in ``gray``: the peak and its neighbours pass.

    On a flat score map (a flat template, or a sprite over a flat picture) nearly every
    place would pass, and the legacy suppression loop is quadratic: the threshold is then
    raised so that at most ``MAX_PASSING`` places pass.
    """
    if template.shape[0] > gray.shape[0] or template.shape[1] > gray.shape[1]:
        return None
    scores = side._match_gray(gray, template)
    finite = scores[np.isfinite(scores)]
    if finite.size == 0:
        return None
    threshold = float(finite.max()) - margin
    if np.count_nonzero(finite >= threshold) <= MAX_PASSING:
        return threshold
    cut = float(np.partition(finite, finite.size - MAX_PASSING)[finite.size - MAX_PASSING])
    return float(np.nextafter(np.float32(cut), np.float32(np.inf)))


Check = Callable[[ModuleType, np.ndarray, np.ndarray], object]


def _region_checks(templates: dict[str, np.ndarray]) -> dict[str, Check]:
    """The per-frame region checks of the Notifier and the location code."""

    def revive(side: ModuleType, frame: np.ndarray, gray: np.ndarray) -> object:
        height, width = frame.shape[:2]
        centre = (height // 4, 3 * height // 4, width // 4, 3 * width // 4)
        return side.multi_match_roi(frame, templates["revive"], centre, threshold=REVIVE, gray=gray)

    def unable_cc(side: ModuleType, frame: np.ndarray, gray: np.ndarray) -> object:
        bottom = gray[frame.shape[0] // 2 :, :]
        hint = side.hash_match(bottom, _hash(templates["unable_cc"]), max_distance=HASH_MAX_DISTANCE)
        return hint, side.multi_match_roi(frame, templates["unable_cc"], "bottom_half", threshold=UNABLE_CC, gray=gray)

    def end_chat(side: ModuleType, frame: np.ndarray, gray: np.ndarray) -> object:
        bottom = gray[frame.shape[0] // 2 :, :]
        hint = side.hash_match(bottom, _hash(templates["end_chat"]), max_distance=HASH_MAX_DISTANCE)
        return hint, side.multi_match_roi(frame, templates["end_chat"], "bottom_half", threshold=END_CHAT, gray=gray)

    def town(side: ModuleType, frame: np.ndarray, _gray: np.ndarray) -> object:
        return side.multi_match_roi(frame, templates["town_quick_move"], "top_left", threshold=DEFAULT)

    return {"revive": revive, "unable_cc": unable_cc, "end_chat": end_chat, "town_quick_move": town}


def _hash(template: np.ndarray) -> int:
    """The template's dHash, as ``src/common/templates.py`` computes it at import."""
    from . import legacy_matching_reference as legacy  # one source for the hash on both sides

    return legacy._compute_dhash(template)


def frame_checks(templates: dict[str, np.ndarray]) -> dict[str, Check]:
    """Every check of one frame: the region checks, and each watched template over the whole frame."""
    checks = _region_checks(templates)
    for name, template in templates.items():
        threshold = MENU_ICON if name == "menu_icon" else DEFAULT

        def whole(side: ModuleType, frame: np.ndarray, _gray: np.ndarray, t=template, th=threshold) -> object:
            return side._multi_match_scored(frame, t, threshold=th)

        checks[f"whole:{name}"] = whole
    return checks


@dataclass
class FrameReport:
    """What the two sides gave on one frame, and how long each took."""

    differences: list[str] = field(default_factory=list)
    hits: int = 0
    legacy_s: float = 0.0
    new_s: float = 0.0


def compare_frame(
    legacy: ModuleType, new: ModuleType, frame: np.ndarray, checks: dict[str, Check], *, legacy_first: bool = True
) -> FrameReport:
    """Run every check on ``frame`` with both sides; the names of the checks whose answers differ.

    ``legacy_first`` says which side runs each check first; the live check alternates it, so
    neither side always meets warm caches.
    """
    report = FrameReport()
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    for name, check in checks.items():
        old, legacy_s = _timed(check, legacy, frame, gray) if legacy_first else (None, 0.0)
        got, new_s = _timed(check, new, frame, gray)
        if not legacy_first:
            old, legacy_s = _timed(check, legacy, frame, gray)
        report.legacy_s += legacy_s
        report.new_s += new_s
        if typed(old) != typed(got):
            report.differences.append(f"{name}: legacy {old!r}, new {got!r}")
        report.hits += _count_hits(old)
    return report


def _timed(check: Check, side: ModuleType, frame: np.ndarray, gray: np.ndarray) -> tuple[object, float]:
    started = time.perf_counter()
    result = check(side, frame, gray)
    return result, time.perf_counter() - started


def _count_hits(result: object) -> int:
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], list):
        return len(result[1])
    if isinstance(result, list):
        return len(result)
    return 0
