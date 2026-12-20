"""Template matching: grayscale cache, scaling, the multi-hit search, regions and hashes."""

from __future__ import annotations

import gc

import cv2
import numpy as np
import pytest
from maple_vision.matching import fingerprint
from maple_vision.matching.gray import GrayCache, to_gray
from maple_vision.matching.region import NAMED_REGIONS, crop, named_region
from maple_vision.matching.scale import (
    REFERENCE_SCALE,
    TemplateScaler,
    at_reference,
    resize_template,
    scale_offset,
)
from maple_vision.matching.search import Hit, find_all, fits, refine_peak, score_map
from maple_vision.minimap.box import Box


def _texture(height: int, width: int, seed: int = 0) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, 255, (height, width), dtype=np.uint8)


def _gray_with(template: np.ndarray, places: list[tuple[int, int]], size: tuple[int, int] = (120, 160)) -> np.ndarray:
    """A dark noisy grayscale picture with ``template`` drawn at each top-left place."""
    gray = np.random.default_rng(1).integers(0, 40, size, dtype=np.uint8)
    height, width = template.shape[:2]
    for x, y in places:
        gray[y : y + height, x : x + width] = template
    return gray


# --- grayscale ----------------------------------------------------------------------------


def test_the_same_image_is_converted_once():
    cache = GrayCache()
    image = np.full((4, 6, 3), 90, np.uint8)
    gray = cache.gray(image)
    assert cache.gray(image) is gray
    assert gray.shape == (4, 6)


def test_a_new_image_never_gets_the_gray_of_a_freed_one():
    # Each image is freed before the next is made, so the next one is often given its id (legacy #44).
    cache = GrayCache()
    ids = []
    for level in range(50):
        image = np.full((5, 7, 3), level, np.uint8)
        ids.append(id(image))
        assert cache.gray(image)[0, 0] == level
        del image
        gc.collect()
    assert len(set(ids)) < len(ids)  # ids were in fact reused


def test_an_equal_copy_is_converted_again_and_clear_forgets():
    cache = GrayCache()
    image = np.full((4, 6, 3), 30, np.uint8)
    gray = cache.gray(image)
    assert cache.gray(image.copy()) is not gray
    assert not cache.empty
    cache.clear()
    assert cache.empty
    assert cache.gray(image) is not gray


def test_bgra_images_convert_too():
    image = np.zeros((3, 3, 4), np.uint8)
    image[..., 2] = 255  # red
    assert to_gray(image)[0, 0] == round(0.299 * 255)


# --- scale --------------------------------------------------------------------------------


def test_the_reference_size_and_near_it():
    assert at_reference(REFERENCE_SCALE)
    assert at_reference((1.009, 0.991))
    assert not at_reference((1.02, 1.0))
    assert not at_reference((1.0, 0.98))


def test_a_template_at_the_reference_size_is_itself():
    template = _texture(10, 12)
    assert TemplateScaler().scaled(template, (1.005, 1.0)) is template


def test_resizes_area_when_shrinking_and_bilinear_when_growing():
    template = _texture(20, 30)
    small = resize_template(template, (0.5, 1.0))
    assert small.shape == (20, 15)
    assert np.array_equal(small, cv2.resize(template, None, fx=0.5, fy=1.0, interpolation=cv2.INTER_AREA))
    large = resize_template(template, (1.5, 1.5))
    assert np.array_equal(large, cv2.resize(template, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_LINEAR))
    nearest = resize_template(template, (1.5, 1.5), cv2.INTER_NEAREST)
    assert np.array_equal(nearest, cv2.resize(template, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_NEAREST))


def test_a_resize_is_kept_per_template_scale_and_interpolation():
    scaler = TemplateScaler()
    template = _texture(20, 30)
    first = scaler.scaled(template, (0.8, 0.8))
    assert scaler.scaled(template, (0.8, 0.8)) is first
    assert scaler.scaled(template, (0.8, 0.8), cv2.INTER_NEAREST) is not first
    assert scaler.scaled(template, (1.2, 1.2)).shape == (24, 36)


def test_a_new_template_never_gets_the_resize_of_a_freed_one():
    scaler = TemplateScaler()
    for level in range(30):
        template = np.full((10, 10), level, np.uint8)
        assert scaler.scaled(template, (0.5, 0.5))[0, 0] == level
        del template
        gc.collect()


def test_offsets_are_scaled_and_rounded():
    assert scale_offset(350, -12, (0.5, 0.5)) == (175, -6)
    assert scale_offset(10.5, 2.5, (1.0, 1.0)) == (10, 2)  # Python rounds halves to even
    assert scale_offset(3, 3, (1.25, 0.8)) == (4, 2)


# --- search -------------------------------------------------------------------------------


def test_fits_compares_height_and_width():
    image = np.zeros((10, 20), np.uint8)
    assert fits(np.zeros((10, 20), np.uint8), image)
    assert not fits(np.zeros((11, 5), np.uint8), image)
    assert not fits(np.zeros((5, 21), np.uint8), image)


def test_one_copy_is_found_at_its_centre_with_its_score():
    template = _texture(10, 14, seed=2)
    hits = find_all(_gray_with(template, [(50, 40)]), template, threshold=0.9)
    assert len(hits) == 1
    assert hits[0].x == pytest.approx(57, abs=0.5)
    assert hits[0].y == pytest.approx(45, abs=0.5)
    assert hits[0].score == pytest.approx(1.0, abs=1e-4)


def test_copies_close_together_count_once_and_far_ones_each():
    template = _texture(10, 10, seed=3)
    gray = _gray_with(template, [(10, 10), (14, 12), (60, 10), (100, 80)])
    hits = find_all(gray, template, threshold=0.5)
    centres = sorted((round(hit.x), round(hit.y)) for hit in hits)
    assert (65, 15) in centres
    assert (105, 85) in centres
    assert len([c for c in centres if c[0] < 30]) == 1  # (10, 10) and (14, 12) are within 20 px


def test_the_best_hit_is_first_and_only_it_lies_between_pixels():
    template = _texture(10, 10, seed=4)
    gray = _gray_with(template, [(10, 10), (80, 60)])
    gray[60:70, 80:90] = cv2.add(gray[60:70, 80:90], np.full((10, 10), 30, np.uint8))  # a worse copy
    hits = find_all(gray, template, threshold=0.6)
    assert hits[0].score >= hits[1].score
    assert all(hit.x == int(hit.x) and hit.y == int(hit.y) for hit in hits[1:])


def test_no_hit_below_the_threshold_or_when_the_template_does_not_fit():
    template = _texture(10, 10, seed=5)
    assert find_all(_gray_with(template, []), template, threshold=0.99) == []
    assert find_all(np.zeros((5, 50), np.uint8), template) == []


def test_without_suppression_only_the_first_hit_in_row_order_is_given():
    template = _texture(8, 8, seed=6)
    gray = _gray_with(template, [(100, 5), (10, 90)])
    for nms_px in (0, -1):
        [hit] = find_all(gray, template, threshold=0.9, nms_px=nms_px)
        assert (round(hit.x), round(hit.y)) == (104, 9)  # the upper copy comes first in row order


def test_a_sprite_is_scored_on_its_own_pixels_only():
    sprite = np.zeros((12, 16, 4), np.uint8)
    sprite[..., :3] = _texture(12, 16, seed=7)[..., None]
    sprite[2:10, 3:13, 3] = 255  # the corners and edges are transparent
    gray = np.random.default_rng(8).integers(0, 255, (60, 80), dtype=np.uint8)
    inside = sprite[..., 3] > 0
    gray[20:32, 30:46][inside] = cv2.cvtColor(sprite[..., :3], cv2.COLOR_BGR2GRAY)[inside]
    [hit] = find_all(gray, sprite, threshold=0.95)
    assert (round(hit.x), round(hit.y)) == (38, 26)


def test_a_sprite_on_a_flat_picture_scores_zero_not_nan():
    sprite = np.full((6, 6, 4), 200, np.uint8)
    sprite[0, 0, 3] = 0
    scores = score_map(np.zeros((20, 20), np.uint8), sprite)
    assert np.isfinite(scores).all()
    assert find_all(np.zeros((20, 20), np.uint8), sprite, threshold=0.5) == []


def test_a_hit_is_a_plain_value():
    assert Hit(1.5, 2.0, 0.9) == Hit(1.5, 2.0, 0.9)


# --- regions ------------------------------------------------------------------------------


def test_named_regions_are_halves_and_quarters_of_the_image():
    assert named_region("top_left", 768, 1366) == Box(0, 0, 683, 384)
    assert named_region("bottom_half", 767, 1365) == Box(0, 383, 1365, 767)
    assert named_region("minimap_area", 768, 1366) == Box(0, 0, 341, 192)
    assert named_region("right_half", 9, 9) == Box(4, 0, 9, 9)
    assert named_region("no_such_region", 10, 20) == Box(0, 0, 20, 10)
    assert len(NAMED_REGIONS) == 10


def test_a_crop_is_a_view_with_slicing_rules():
    image = np.arange(100, dtype=np.uint8).reshape(10, 10)
    part = crop(image, Box(2, 3, 5, 4))
    assert part.tolist() == [[32, 33, 34]]
    assert np.shares_memory(part, image)
    assert crop(image, Box(8, 8, 20, 20)).shape == (2, 2)  # past the edge: cut short
    assert crop(image, Box(-2, 0, 10, 1)).shape == (1, 2)  # negative: counted from the end, as Python does


# --- fingerprints -------------------------------------------------------------------------


def test_a_hash_has_one_bit_per_brighter_right_neighbour():
    ramp = np.tile(np.arange(9, dtype=np.uint8) * 20, (8, 1))  # brighter to the right everywhere
    assert fingerprint.dhash(ramp) == (1 << 64) - 1
    assert fingerprint.dhash(np.zeros((8, 9), np.uint8)) == 0
    assert fingerprint.dhash(np.zeros((16, 17), np.uint8), hash_size=16) == 0


def test_distance_counts_differing_bits_and_resembles_uses_it():
    assert fingerprint.distance(0b1011, 0b0001) == 2
    picture = _texture(40, 60, seed=9)
    own = fingerprint.dhash(picture)
    assert fingerprint.resembles(picture, own, max_distance=0)
    assert not fingerprint.resembles(picture, own ^ 0b111, max_distance=2)
    assert fingerprint.resembles(picture, own ^ 0b111, max_distance=3)


def test_a_nan_neighbour_leaves_the_whole_pixel():
    scores = np.array([[0.1, 0.5, 0.1], [np.nan, 0.9, 0.5], [0.1, np.nan, 0.1]], np.float32)
    assert refine_peak(scores, 1, 1) == (1.0, 1.0)
