"""Find the WZ sprite a legacy screenshot template was cropped from.

Two geometric relations are tried for every size-compatible sprite:

* **sprite in template**: the template is a screenshot crop around a whole
  sprite (e.g. a button with some background). The sprite is slid over the
  template, and only its fully opaque pixels count: the game blends a
  half-transparent pixel over whatever lies behind it, so that pixel looks
  different in every screenshot. See ``sprite_pixels`` for the exceptions.
* **template in sprite**: the template is a crop of part of a bigger sprite
  (e.g. the header strip of a window background).

Scores are grayscale ``TM_CCOEFF_NORMED`` like the legacy matcher, so a
source with score >= ``ACCEPT_SCORE`` reproduces legacy behaviour.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import cv2
import numpy as np

from .sprites import ALPHA_OPAQUE, Sprite, imread_any, load_bgr_and_mask, load_gray_and_mask

MIN_SPRITE_SIDE = 6  # smaller sprites match anything
MIN_COVER_INSIDE = 0.30  # sprite must cover >= 30% of the template's area
MIN_COVER_CROP = 0.15  # template must cover >= 15% of the sprite's area
SIZE_SLACK_PX = 2  # templates are sometimes cropped a pixel tight
MIN_MASK_FRACTION = 0.25  # sprites that are mostly transparent are unreliable
# The opaque pixels themselves must also cover this much of the template. Without it a
# small opaque core (a digit, an arrow) matches part of an unrelated button.
MIN_OPAQUE_COVER = 0.30
# Opaque pixels with less spread than one grey level hold no picture: the sprite's
# shape is in its alpha (white text, for one). Such a sprite is scored as before.
FLAT_GRAY_STD = 1.0
ACCEPT_SCORE = 0.90  # strong enough to replace the screenshot template
TOP_K = 5
SHORTLIST_FACTOR = 4  # grayscale shortlist size = TOP_K * this
NEAR_TIE = 0.08  # grayscale scores within this of the best are re-ranked by colour
#                              (screenshot crops include blended background, which costs the true
#                              sprite a few hundredths of grayscale score, e.g. the minimap user dot)
COLOR_DECIMALS = 2  # colour scores equal to 2 dp count as a tie (then names decide)
MIN_TOKEN_LEN = 3  # ignore tiny name fragments like "a", "c", "bg"


class Relation(StrEnum):
    """How the sprite relates to the legacy template."""

    SPRITE_IN_TEMPLATE = "sprite_in_template"
    TEMPLATE_IN_SPRITE = "template_in_sprite"


@dataclass(frozen=True)
class Candidate:
    """One scored sprite for a template.

    ``score`` is the grayscale legacy-style score used for search;
    ``color_score`` re-ranks the shortlist so the right button *state*
    (normal vs disabled vs hover) wins, which grayscale cannot distinguish.
    """

    sprite: Sprite
    relation: Relation
    score: float
    offset: tuple[int, int]  # top-left of the smaller image inside the larger one
    color_score: float = 0.0


@dataclass(frozen=True)
class TemplateImage:
    """A legacy template as grayscale (search) and BGR (re-rank) pixels."""

    path: Path
    gray: np.ndarray
    bgr: np.ndarray

    @property
    def width(self) -> int:
        """Pixel width."""
        return int(self.gray.shape[1])

    @property
    def height(self) -> int:
        """Pixel height."""
        return int(self.gray.shape[0])


def load_template(path: Path) -> TemplateImage | None:
    """Load a legacy template (grayscale like the legacy matcher, plus BGR for re-ranking)."""
    bgr = imread_any(path, cv2.IMREAD_COLOR)
    if bgr is None:
        return None
    return TemplateImage(path, cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), bgr)


def relation_for(template: TemplateImage, sprite: Sprite) -> Relation | None:
    """Which comparison makes sense for this pair, or None if sizes are incompatible."""
    if min(sprite.width, sprite.height) < MIN_SPRITE_SIDE:
        return None
    t_area = template.width * template.height
    fits_inside = sprite.width <= template.width + SIZE_SLACK_PX and sprite.height <= template.height + SIZE_SLACK_PX
    if fits_inside and sprite.area >= MIN_COVER_INSIDE * t_area:
        return Relation.SPRITE_IN_TEMPLATE
    contains = template.width <= sprite.width and template.height <= sprite.height
    if contains and t_area >= MIN_COVER_CROP * sprite.area:
        return Relation.TEMPLATE_IN_SPRITE
    return None


def _pad_to(image: np.ndarray, height: int, width: int) -> np.ndarray:
    """Edge-pad so a sprite up to SIZE_SLACK_PX larger than the template still fits."""
    pad_y, pad_x = max(0, height - image.shape[0]), max(0, width - image.shape[1])
    if pad_y == 0 and pad_x == 0:
        return image
    return cv2.copyMakeBorder(image, 0, pad_y, 0, pad_x, cv2.BORDER_REPLICATE)


def _best(result: np.ndarray) -> tuple[float, tuple[int, int]]:
    result = np.nan_to_num(result, nan=-1.0, posinf=-1.0, neginf=-1.0)
    _, score, _, loc = cv2.minMaxLoc(result)
    return float(score), (int(loc[0]), int(loc[1]))


@dataclass(frozen=True)
class SpritePixels:
    """A sprite's pixels as they are compared inside a screenshot crop.

    ``mask`` is 255 on the pixels that count. ``min_cover`` is the share of the
    template's area those pixels must cover for the score to mean anything.
    """

    bgr: np.ndarray
    mask: np.ndarray
    min_cover: float

    @property
    def gray(self) -> np.ndarray:
        """Grayscale pixels, as the legacy matcher sees them."""
        return cv2.cvtColor(self.bgr, cv2.COLOR_BGR2GRAY)


def sprite_pixels(path: Path) -> SpritePixels | None:
    """The pixels of a sprite that count when it is found inside a screenshot crop.

    Normally only the fully opaque ones. When there are none, or they are all one
    grey level (``FLAT_GRAY_STD``), the sprite's shape is in its alpha; then every
    visible pixel counts, put on black, as ``load_bgr_and_mask`` gives them. That
    is the old measure, and it is right on a dark background only.
    """
    opaque = load_bgr_and_mask(path, min_alpha=ALPHA_OPAQUE)
    if opaque is None:
        return None
    bgr, mask = opaque
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if np.any(mask) and float(np.std(gray[mask > 0])) >= FLAT_GRAY_STD:
        return SpritePixels(bgr, mask, MIN_OPAQUE_COVER)
    visible = load_bgr_and_mask(path)
    if visible is None:
        return None
    return SpritePixels(visible[0], visible[1], 0.0)


def _too_few_pixels(template: TemplateImage, pixels: SpritePixels) -> bool:
    counted = float(np.count_nonzero(pixels.mask))
    if counted < MIN_MASK_FRACTION * pixels.mask.size:
        return True
    return counted < pixels.min_cover * template.width * template.height


def score_pair(template: TemplateImage, sprite: Sprite, relation: Relation) -> Candidate | None:
    """Score one sprite against one template under the given relation."""
    if relation is Relation.SPRITE_IN_TEMPLATE:
        pixels = sprite_pixels(sprite.path)
        if pixels is None or _too_few_pixels(template, pixels):
            return None
        sprite_gray = pixels.gray
        haystack = _pad_to(template.gray, sprite_gray.shape[0], sprite_gray.shape[1])
        result = cv2.matchTemplate(haystack, sprite_gray, cv2.TM_CCOEFF_NORMED, mask=pixels.mask)
    else:
        loaded = load_gray_and_mask(sprite.path)
        if loaded is None:
            return None
        result = cv2.matchTemplate(loaded[0], template.gray, cv2.TM_CCOEFF_NORMED)
    score, offset = _best(result)
    return Candidate(sprite, relation, score, offset)


def color_score(template: TemplateImage, candidate: Candidate) -> float:
    """Masked colour agreement at the matched offset, in [0, 1] (1 = identical colours).

    1 - mean absolute BGR difference over the sprite pixels the score counted
    (``sprite_pixels`` for a sprite in the template, every visible pixel for a
    template in a sprite), so a grey disabled button scores far below the
    coloured normal state even when their grayscale structure is identical.
    """
    x, y = candidate.offset
    if candidate.relation is Relation.SPRITE_IN_TEMPLATE:
        pixels = sprite_pixels(candidate.sprite.path)
        if pixels is None:
            return 0.0
        h, w = pixels.bgr.shape[:2]
        haystack = _pad_to(template.bgr, h, w)
        return _colour_agreement(haystack[y : y + h, x : x + w], pixels.bgr, pixels.mask > 0)
    loaded = load_bgr_and_mask(candidate.sprite.path)
    if loaded is None:
        return 0.0
    sprite_bgr, mask = loaded
    h, w = template.bgr.shape[:2]
    return _colour_agreement(sprite_bgr[y : y + h, x : x + w], template.bgr, mask[y : y + h, x : x + w] > 0)


def _colour_agreement(window: np.ndarray, reference: np.ndarray, visible: np.ndarray) -> float:
    if window.shape != reference.shape or not visible.any():
        return 0.0
    diff = np.abs(window.astype(np.int16) - reference.astype(np.int16))[visible]
    return float(1.0 - diff.mean() / 255.0)


def find_sources(template: TemplateImage, sprites: Iterable[Sprite], top_k: int = TOP_K) -> list[Candidate]:
    """The ``top_k`` best sprites for ``template`` (best first).

    Search by grayscale score (structure), then re-rank a shortlist of
    near-ties by colour so the correct button state is chosen.
    """
    scored: list[Candidate] = []
    for sprite in sprites:
        relation = relation_for(template, sprite)
        if relation is None:
            continue
        candidate = score_pair(template, sprite, relation)
        if candidate is not None:
            scored.append(candidate)
    scored.sort(key=lambda c: c.score, reverse=True)
    shortlist = scored[: top_k * SHORTLIST_FACTOR]
    best_gray = shortlist[0].score if shortlist else 0.0
    near_ties = [c for c in shortlist if c.score >= best_gray - NEAR_TIE]
    rescored = [_with_color(template, c) for c in near_ties]
    tokens = name_tokens(template.path.stem)
    # colour first (button state), then a node whose name matches the template's
    # (pixel-identical sprites are often reused under several nodes), then structure
    rescored.sort(
        key=lambda c: (round(c.color_score, COLOR_DECIMALS), name_match(tokens, c.sprite.wz_path), c.score),
        reverse=True,
    )
    rest = [c for c in shortlist if c not in near_ties]
    return (rescored + rest)[:top_k]


def name_tokens(stem: str) -> set[str]:
    """Lower-case words of a file stem: ``other_player`` -> {"other", "player"}."""
    return {t for t in re.split(r"[_\-\s]+", stem.lower()) if len(t) >= MIN_TOKEN_LEN}


def name_match(tokens: set[str], wz_path: str) -> int:
    """How many template-name tokens appear as WZ path segments (higher = better named)."""
    segments = {s.lower() for s in wz_path.split("/")}
    return sum(1 for t in tokens if t in segments)


def _with_color(template: TemplateImage, candidate: Candidate) -> Candidate:
    return Candidate(
        candidate.sprite, candidate.relation, candidate.score, candidate.offset, color_score(template, candidate)
    )
