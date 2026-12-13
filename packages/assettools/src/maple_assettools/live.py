"""Verify catalogued assets against live game frames (P1 parity gate).

For every ``wz`` / ``review`` catalog entry, both the extracted WZ sprite
(alpha-masked) and the legacy screenshot crop are matched against each frame.
The legacy crop is the reference: wherever it is found, the WZ sprite must be
found at the same spot. Per asset the best frame decides the verdict:

    confirmed  legacy and WZ both found, same location (WZ can replace legacy)
    wz_miss    legacy found, WZ not found or elsewhere (WZ source is wrong)
    wz_only    WZ found, legacy not (legacy crop stale, or WZ false positive)
    absent     neither found: the element is not on screen in these frames
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType

import cv2
import numpy as np

from .catalog import Entry, Status
from .manifest import GAME_DIR
from .sprites import imread_any, load_bgr_and_mask

FOUND_SCORE = 0.80  # legacy detect_template threshold for buttons/popups
# WZ sprites often carry padding the legacy crop trimmed off, so "same place" means
# the smaller box lies (mostly) inside the larger one, not equal top-left corners
MIN_CONTAINMENT = 0.8
MIN_MASK_PIXELS = 16  # masks this sparse make TM_CCOEFF_NORMED meaningless
# how far under FOUND_SCORE a WZ peak may sit and still agree with a found legacy crop
NEAR_MARGIN = 0.10
# a legacy crop peaking this high at the WZ match's spot still locates it
# (crops cut with map-specific background score low on other maps)
LEGACY_LOCATE_MIN = 0.50


class Verdict(StrEnum):
    """Outcome for one asset over all frames."""

    CONFIRMED = "confirmed"
    WZ_MISS = "wz_miss"
    WZ_ONLY = "wz_only"
    ABSENT = "absent"


@dataclass(frozen=True)
class Match:
    """Best match of one template in one frame: score and box (top-left, size)."""

    score: float
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class FrameCounts:
    """Per-frame verdict tally for one asset over the whole frame set (P1 parity gate).

    With the legacy crop as the reference: ``wz_miss`` frames are WZ recall
    failures and ``wz_only`` frames are WZ hits the legacy crop doesn't confirm.
    """

    confirmed: int = 0
    wz_miss: int = 0
    wz_only: int = 0
    absent: int = 0

    @property
    def parity(self) -> bool:
        """WZ recall >= legacy and no unconfirmed WZ hits on these frames."""
        return self.wz_miss == 0 and self.wz_only == 0


@dataclass(frozen=True)
class AssetResult:
    """Verdict for one asset plus the frame that decided it."""

    id: str
    status: str
    verdict: Verdict
    frame: str
    wz: Match | None
    legacy: Match | None
    counts: FrameCounts = FrameCounts()
    legacy_stale: bool = False

    @property
    def passes_parity(self) -> bool:
        """No WZ recall loss; wz_only frames are tolerated only for a reviewed stale legacy crop."""
        if self.counts.wz_miss:
            return False
        return self.legacy_stale or self.counts.wz_only == 0


def best_match(frame: np.ndarray, template: np.ndarray, mask: np.ndarray | None = None) -> Match | None:
    """Highest TM_CCOEFF_NORMED score, or None if the template can't fit or the mask is empty."""
    th, tw = template.shape[:2]
    fh, fw = frame.shape[:2]
    if th > fh or tw > fw:
        return None
    if mask is not None and int(np.count_nonzero(mask)) < MIN_MASK_PIXELS:
        return None
    result = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED, mask=mask)
    # masked matching yields inf/nan where the masked window has no variance
    result = np.nan_to_num(result, nan=-1.0, posinf=-1.0, neginf=-1.0)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    return Match(float(score), int(x), int(y), tw, th)


def _found(match: Match | None) -> bool:
    return match is not None and match.score >= FOUND_SCORE


def containment(a: Match, b: Match) -> float:
    """Share of the smaller box's area that lies inside the other box (0..1)."""
    ix = max(0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
    iy = max(0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
    smaller = min(a.w * a.h, b.w * b.h)
    if smaller <= 0:
        return 0.0
    return (ix * iy) / smaller


def _same_place(a: Match, b: Match) -> bool:
    return containment(a, b) >= MIN_CONTAINMENT


def _agree(stronger: Match | None, weaker: Match | None, weaker_min: float) -> bool:
    """Weaker template still peaks at the stronger one's spot, above WEAKER_MIN."""
    if stronger is None or weaker is None:
        return False
    return weaker.score >= weaker_min and _same_place(stronger, weaker)


def verdict(wz: Match | None, legacy: Match | None) -> Verdict:
    """Classify one frame's pair of matches.

    Both templates peaking at the same place is agreement even when one sits
    just under FOUND_SCORE: a WZ sprite a hair below the cutoff where the
    legacy crop clears it (overlapping minimap markers), or a stale legacy
    crop with baked-in background that only reaches LEGACY_LOCATE_MIN where
    the WZ sprite is found. Peaks in different places stay a miss / wz_only.
    """
    wz_found, legacy_found = _found(wz), _found(legacy)
    if wz_found and legacy_found:
        return (
            Verdict.CONFIRMED if wz is not None and legacy is not None and _same_place(wz, legacy) else Verdict.WZ_MISS
        )
    if legacy_found:
        return Verdict.CONFIRMED if _agree(legacy, wz, FOUND_SCORE - NEAR_MARGIN) else Verdict.WZ_MISS
    if wz_found:
        return Verdict.CONFIRMED if _agree(wz, legacy, LEGACY_LOCATE_MIN) else Verdict.WZ_ONLY
    return Verdict.ABSENT


# lower rank wins when choosing the deciding frame for an asset
_RANK = MappingProxyType({Verdict.CONFIRMED: 0, Verdict.WZ_MISS: 1, Verdict.WZ_ONLY: 2, Verdict.ABSENT: 3})


def _rank_key(item: tuple[Verdict, Match | None, Match | None, str]) -> tuple[int, float]:
    v, wz, legacy, _ = item
    best = max((m.score for m in (wz, legacy) if m is not None), default=-1.0)
    return _RANK[v], -best


def _load_templates(
    entry: Entry, assets_dir: Path, repo_root: Path
) -> tuple[tuple[np.ndarray, np.ndarray] | None, np.ndarray | None]:
    wz = load_bgr_and_mask(assets_dir / GAME_DIR / f"{entry.id}.png")
    legacy = imread_any(repo_root / entry.legacy, cv2.IMREAD_COLOR)
    return wz, legacy


REFERENCE_SIZE = (1366, 768)  # client size the catalog's roi coordinates refer to


def crop_roi(frame: np.ndarray, roi: tuple[int, int, int, int] | None) -> tuple[np.ndarray, int, int]:
    """The part of FRAME inside ROI (scaled from the reference size), plus its offset."""
    if roi is None:
        return frame, 0, 0
    fh, fw = frame.shape[:2]
    sx, sy = fw / REFERENCE_SIZE[0], fh / REFERENCE_SIZE[1]
    x0 = max(0, round(roi[0] * sx))
    y0 = max(0, round(roi[1] * sy))
    x1 = min(fw, round((roi[0] + roi[2]) * sx))
    y1 = min(fh, round((roi[1] + roi[3]) * sy))
    return frame[y0:y1, x0:x1], x0, y0


def _shift(match: Match | None, dx: int, dy: int) -> Match | None:
    if match is None:
        return None
    return Match(match.score, match.x + dx, match.y + dy, match.w, match.h)


def verify_entry(entry: Entry, frames: dict[str, np.ndarray], assets_dir: Path, repo_root: Path) -> AssetResult:
    """Match one asset against every frame (within its roi) and keep the most informative frame."""
    wz_tpl, legacy_tpl = _load_templates(entry, assets_dir, repo_root)
    per_frame: list[tuple[Verdict, Match | None, Match | None, str]] = []
    for name, full in frames.items():
        frame, dx, dy = crop_roi(full, entry.roi)
        wz = _shift(best_match(frame, wz_tpl[0], wz_tpl[1]), dx, dy) if wz_tpl is not None else None
        legacy = _shift(best_match(frame, legacy_tpl), dx, dy) if legacy_tpl is not None else None
        per_frame.append((verdict(wz, legacy), wz, legacy, name))
    if not per_frame:
        return AssetResult(entry.id, entry.status.value, Verdict.ABSENT, "", None, None)
    v, wz, legacy, name = min(per_frame, key=_rank_key)
    tally = {verdict_: sum(1 for item in per_frame if item[0] is verdict_) for verdict_ in Verdict}
    counts = FrameCounts(
        confirmed=tally[Verdict.CONFIRMED],
        wz_miss=tally[Verdict.WZ_MISS],
        wz_only=tally[Verdict.WZ_ONLY],
        absent=tally[Verdict.ABSENT],
    )
    return AssetResult(entry.id, entry.status.value, v, name, wz, legacy, counts, entry.legacy_stale)


def parity_failures(results: list[AssetResult]) -> list[AssetResult]:
    """Entries trusted as ``wz`` that miss or over-detect on any frame (P1 exit gate)."""
    return [r for r in results if r.status == Status.WZ.value and not r.passes_parity]


def load_frames(frames_dir: Path) -> dict[str, np.ndarray]:
    """Every PNG/JPEG under ``frames_dir`` as BGR, keyed by file name."""
    frames: dict[str, np.ndarray] = {}
    for path in sorted(frames_dir.iterdir()):
        if path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
            continue
        image = imread_any(path, cv2.IMREAD_COLOR)
        if image is not None:
            frames[path.name] = image
    return frames


def verify_live(
    entries: list[Entry], frames: dict[str, np.ndarray], assets_dir: Path, repo_root: Path
) -> list[AssetResult]:
    """Verdicts for every entry that has a WZ source."""
    wz_entries = [e for e in entries if e.status in (Status.WZ, Status.REVIEW)]
    return [verify_entry(e, frames, assets_dir, repo_root) for e in wz_entries]


def result_json(result: AssetResult) -> dict[str, object]:
    """JSON-ready dict for one result."""
    data = asdict(result)
    data["verdict"] = result.verdict.value
    data["counts"]["parity"] = result.counts.parity
    data["passes_parity"] = result.passes_parity
    return data
