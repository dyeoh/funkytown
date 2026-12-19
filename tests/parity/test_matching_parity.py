"""Parity: template matching through ``maple_vision.matching`` against the legacy matcher.

The legacy side is ``legacy_matching_reference``, a frozen verbatim copy of the matching
functions of ``src/common/utils.py`` (``legacy-baseline`` plus the grayscale fix of #44).
The new side is today's ``src/common/utils.py``: the adapter over ``maple_vision.matching``
that every legacy caller goes through.

Gate (docs/port-backlog.md, R3): the same matches, in the same order, with the same
values and the same number types (the best hit in float between pixels, the others in
int), on real frames from the VMs with every template of the repository, on scaled
clients, in regions, by hash, and on drawn edge cases; and a frame made after another
was freed gets its own grayscale.

Real frames: the 11 full 1366x768 client frames under ``tests/fixtures/lie_detector``
(Maple and Maple2, 2026-12), and 53 other real pictures, most of them smaller: minimap areas and minimap
pictures, buff bars, the cash storage panel and pet dialog, the town quick-move button,
max-meso crops and the PIN field.
"""

from __future__ import annotations

import gc
import types

import cv2
import numpy as np
import pytest
from maple_vision.matching import search
from src.common import config, templates, utils

from . import legacy_matching_reference as legacy
from .matching_cases import (
    ASSETS,
    GAME_SPRITES,
    ROOT,
    all_templates,
    client,
    compare_frame,
    frame_checks,
    threshold_near_best,
    typed,
    watched_templates,
)

FIXTURES = ROOT / "tests" / "fixtures"
FULL_NAMES = (
    "countdown09",
    "covered",
    "green",
    "neg_effects1",
    "neg_effects2",
    "neg_effects3",
    "neg_game_menu",
    "neg_jail",
    "pink",
    "round",
    "round_covered",
)
FULL_FRAMES = [FIXTURES / "lie_detector" / f"starburst_{name}.jpg" for name in FULL_NAMES]  # 1366x768 clients
# Every template on a whole frame takes about 20 s on the development PC (three matches per
# template): one frame in the merge gate, two more in the nightly run (-m slow).
SWEEP_FRAMES = (
    "starburst_neg_game_menu.jpg",
    pytest.param("starburst_round.jpg", marks=pytest.mark.slow),
    pytest.param("starburst_neg_effects1.jpg", marks=pytest.mark.slow),
)
REGION_TEMPLATES = 10  # templates matched in each region, with and without a grayscale given
AREA_FOLDERS = ("minimap", "minimap/pictures", "minimap/clipped", "pet_storage", "town", "meso_cap", "pin_field")
SWEEP_AREA_FOLDERS = ("minimap", "pet_storage", "town", "meso_cap", "pin_field")  # minimap pictures: markers only
NO_UI_FRAMES = ("starburst_neg_jail.jpg",)  # the Room of Truth: no menu, no world map icon
NEAR_BEST = 0.02  # a threshold this far under a template's best score lets its peak and neighbours through
SCALES = ((0.8, 0.8), (1.25, 1.25), (0.9, 0.85), (1.005, 0.995), (0.5, 1.5))
NMS_DISTANCES = (-1, 0, 5, 20, 50)
THRESHOLDS = (0.5, 0.9, 0.999, 1.0)


def _areas(folders: tuple[str, ...] = AREA_FOLDERS) -> list[np.ndarray]:
    paths = []
    for folder in folders:
        paths += [p for p in sorted((FIXTURES / folder).iterdir()) if p.suffix in (".png", ".jpg")]
    return [cv2.imread(str(path)) for path in paths]


@pytest.fixture(scope="module")
def every_template() -> dict[str, np.ndarray]:
    return all_templates()


@pytest.fixture(scope="module")
def watched() -> dict[str, np.ndarray]:
    return watched_templates()


@pytest.fixture(autouse=True)
def at_client(monkeypatch):
    """Both sides read the same client scale; no capture until a test sets one."""

    def set_scale(scale: tuple[float, float] | None) -> None:
        capture = client(scale)
        monkeypatch.setattr(config, "capture", capture, raising=False)
        monkeypatch.setattr(legacy.config, "capture", capture)

    set_scale(None)
    return set_scale


def _sweep(image: np.ndarray, templates_by_name: dict[str, np.ndarray]) -> tuple[list[str], int, int]:
    """Every template on ``image`` near its best score: the differences, the calls compared, the hits."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    differences, compared, hits = [], 0, 0
    for name, template in templates_by_name.items():
        threshold = threshold_near_best(legacy, gray, template, NEAR_BEST)
        if threshold is None:
            continue
        old = legacy._multi_match_scored(image, template, threshold=threshold)
        new = utils._multi_match_scored(image, template, threshold=threshold)
        compared += 1
        hits += len(old)
        if typed(old) != typed(new):
            differences.append(f"{name}: legacy {old!r}, new {new!r}")
    return differences, compared, hits


# --- real frames, every template ------------------------------------------------------------


def test_the_corpus_is_what_the_docstring_says():
    assert [cv2.imread(str(path)).shape for path in FULL_FRAMES] == [(768, 1366, 3)] * 11
    assert len(_areas()) == 53


@pytest.mark.parametrize("name", SWEEP_FRAMES)
def test_every_template_finds_the_same_on_a_real_frame(name: str, every_template: dict[str, np.ndarray]):
    frame = cv2.imread(str(FIXTURES / "lie_detector" / name))
    differences, compared, hits = _sweep(frame, every_template)
    assert differences == []
    assert compared >= 160
    assert hits > compared  # every template finds its peak, many find neighbours or other places too


def test_every_template_finds_the_same_on_real_pictures(every_template: dict[str, np.ndarray]):
    differences, compared = [], 0
    for area in _areas(SWEEP_AREA_FOLDERS):
        found, calls, _hits = _sweep(area, every_template)
        differences += found
        compared += calls
    assert differences == []
    assert compared > 1500


@pytest.mark.parametrize("path", FULL_FRAMES, ids=lambda p: p.name)
def test_the_per_frame_checks_agree_on_every_full_frame(path, watched: dict[str, np.ndarray]):
    report = compare_frame(legacy, utils, cv2.imread(str(path)), frame_checks(watched))
    assert report.differences == []
    # Not a corpus where nothing is found: the menu and world-map icons are on every in-game frame.
    assert (report.hits > 0) == (path.name not in NO_UI_FRAMES)


# --- the minimap markers, as the Notifier matches them ----------------------------------------


@pytest.mark.parametrize("ranges_name", ["RUNE_RANGES", "OTHER_RANGES"])
def test_minimap_markers_on_real_minimap_pictures(ranges_name: str):
    from src.modules import notifier

    ranges = getattr(notifier, ranges_name)
    template = notifier.RUNE_TEMPLATE if ranges_name == "RUNE_RANGES" else notifier.OTHER_TEMPLATE
    pictures = sorted((FIXTURES / "minimap" / "pictures").glob("*.png"))
    pictures += sorted((FIXTURES / "minimap" / "clipped").glob("*.png"))
    for path in pictures:
        filtered = utils.filter_color(cv2.imread(str(path)), ranges)
        for threshold in (0.5, 0.9):
            old = legacy.multi_match(filtered, template, threshold=threshold)
            assert typed(utils.multi_match(filtered, template, threshold=threshold)) == typed(old), path.name


# --- scaled clients ---------------------------------------------------------------------------


@pytest.mark.parametrize("scale", SCALES)
def test_scaled_clients_find_the_same(scale, at_client, watched: dict[str, np.ndarray]):
    at_client(scale)
    for name in ("starburst_round.jpg", "starburst_neg_game_menu.jpg"):
        frame = cv2.imread(str(FIXTURES / "lie_detector" / name))
        frame = cv2.resize(frame, None, fx=scale[0], fy=scale[1], interpolation=cv2.INTER_AREA)
        report = compare_frame(legacy, utils, frame, frame_checks(watched))
        assert report.differences == []


@pytest.mark.parametrize("scale", SCALES)
def test_scaled_templates_are_the_same_pixels(scale, at_client, every_template: dict[str, np.ndarray]):
    at_client(scale)
    for template in every_template.values():
        for interpolation in (None, cv2.INTER_NEAREST):
            old = legacy.scale_template(template, interpolation)
            new = utils.scale_template(template, interpolation)
            assert typed(new) == typed(old)
            assert (new is template) == (old is template)  # at the reference size: the template itself


def test_scaling_twice_gives_the_kept_resize(at_client, watched: dict[str, np.ndarray]):
    at_client((0.8, 0.8))
    template = watched["revive"]
    assert utils.scale_template(template) is utils.scale_template(template)
    assert legacy.scale_template(template) is legacy.scale_template(template)


def test_no_capture_and_no_template(at_client, watched: dict[str, np.ndarray]):
    template = watched["revive"]
    assert utils.scale_template(template) is template
    assert legacy.scale_template(template) is template
    at_client((0.8, 0.8))
    assert utils.scale_template(None) is None
    assert legacy.scale_template(None) is None


@pytest.mark.parametrize("scale", [None, (1.0, 1.0), *SCALES])
def test_offsets_scale_the_same(scale, at_client):
    at_client(scale)
    for offset in ((0, 0), (350, -12), (10.5, 2.5), (-7.5, 11.49), (683, 384), (1, 1)):
        assert typed(utils.scale_offset(*offset)) == typed(legacy.scale_offset(*offset))


def test_offsets_with_a_window_that_has_no_scale(monkeypatch):
    capture = client((1.0, 1.0))
    capture.window = {"left": 0, "top": 0}
    monkeypatch.setattr(config, "capture", capture, raising=False)
    monkeypatch.setattr(legacy.config, "capture", capture)
    assert utils.scale_offset(13.5, 7) == legacy.scale_offset(13.5, 7) == (14, 7)


# --- regions ----------------------------------------------------------------------------------

REGIONS = (
    "top_left",
    "top_right",
    "bottom_left",
    "bottom_right",
    "top_half",
    "bottom_half",
    "left_half",
    "right_half",
    "top_quarter",
    "minimap_area",
    "no_such_region",
    (192, 576, 341, 1024),
    (0, 384, 0, 1366),
    (700, 900, 1300, 1500),  # over the frame's edge
    (-100, 768, -300, 1366),  # negative: Python's slicing rules
    (300, 300, 10, 20),  # empty
)


@pytest.mark.parametrize("region", REGIONS, ids=str)
def test_regions_cut_the_same_part(region):
    frame = cv2.imread(str(FIXTURES / "lie_detector" / "starburst_round.jpg"))
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    for given in (gray, None):
        old_frame, old_gray, old_offset = legacy.get_roi(frame, region, given)
        new_frame, new_gray, new_offset = utils.get_roi(frame, region, given)
        assert typed(new_frame) == typed(old_frame)
        assert typed(new_gray) == typed(old_gray)
        assert typed(new_offset) == typed(old_offset)


def test_a_missing_frame_has_no_region():
    assert utils.get_roi(None, "top_left") == legacy.get_roi(None, "top_left") == (None, None, (0, 0))
    assert utils.multi_match_roi(None, np.zeros((3, 3), np.uint8), "top_left") == []


@pytest.mark.parametrize("region", REGIONS, ids=str)
def test_region_matches_are_the_same(region, every_template: dict[str, np.ndarray]):
    frame = cv2.imread(str(FIXTURES / "lie_detector" / "starburst_neg_game_menu.jpg"))
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    names = [name for name in every_template if "ui" in name][::8][:REGION_TEMPLATES]
    for name in names:
        template = every_template[name]
        for given in (gray, None):
            old = legacy.multi_match_roi(frame, template, region, threshold=0.6, gray=given)
            new = utils.multi_match_roi(frame, template, region, threshold=0.6, gray=given)
            assert typed(new) == typed(old), name


# --- hashes -----------------------------------------------------------------------------------


def test_hashes_are_the_same_on_real_frames(every_template: dict[str, np.ndarray]):
    reference_hashes = [legacy._compute_dhash(t) for t in every_template.values() if t.ndim == 2]
    for path in FULL_FRAMES:
        gray = cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2GRAY)
        for region in ("bottom_half", "top_left", "minimap_area", (100, 140, 600, 700)):
            _, part, _ = legacy.get_roi(gray, region, gray)
            for size in (8, 16):
                assert utils.dhash(part, size) == legacy.dhash(part, size)
            for template_hash in reference_hashes[::10]:
                for distance in (0, 10, 12, 32, 64):
                    old = legacy.hash_match(part, template_hash, max_distance=distance)
                    assert utils.hash_match(part, template_hash, max_distance=distance) is old


def test_template_hashes_are_the_same(every_template: dict[str, np.ndarray]):
    for template in every_template.values():
        if template.ndim == 2:
            assert templates._compute_dhash(template) == legacy._compute_dhash(template)
    assert templates._compute_dhash(None) is legacy._compute_dhash(None) is None
    assert templates.REVIVE_HASH == legacy._compute_dhash(templates.REVIVE_TEMPLATE)


# --- drawn edge cases -------------------------------------------------------------------------


def _textured(height: int, width: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, 255, (height, width), dtype=np.uint8)


def _stamped(places: list[tuple[int, int]], template: np.ndarray, size=(200, 300), seed=1) -> np.ndarray:
    """A noisy BGR frame with ``template`` drawn at each top-left place (equal copies score the same)."""
    frame = np.random.default_rng(seed).integers(0, 60, (*size, 3), dtype=np.uint8)
    height, width = template.shape[:2]
    for x, y in places:
        frame[y : y + height, x : x + width] = cv2.cvtColor(template, cv2.COLOR_GRAY2BGR)
    return frame


def _same_everywhere(frame: np.ndarray, template: np.ndarray, **kwargs) -> None:
    old = legacy._multi_match_scored(frame, template, **kwargs)
    assert typed(utils._multi_match_scored(frame, template, **kwargs)) == typed(old)
    old_plain = legacy.multi_match(frame, template, **kwargs)
    assert typed(utils.multi_match(frame, template, **kwargs)) == typed(old_plain)


@pytest.mark.parametrize("nms", NMS_DISTANCES)
@pytest.mark.parametrize("threshold", THRESHOLDS)
def test_equal_copies_near_and_far(nms, threshold):
    template = _textured(12, 16, seed=3)
    places = [(10, 10), (14, 12), (40, 10), (40, 30), (200, 150), (210, 150), (283, 187), (0, 0), (150, 0)]
    _same_everywhere(_stamped(places, template), template, threshold=threshold, nms_threshold=nms)


@pytest.mark.parametrize("seed", range(12))
def test_random_copies_with_noise(seed):
    rng = np.random.default_rng(seed)
    template = _textured(int(rng.integers(5, 25)), int(rng.integers(5, 25)), seed=seed)
    places = [(int(rng.integers(0, 270)), int(rng.integers(0, 170))) for _ in range(int(rng.integers(1, 30)))]
    frame = _stamped(places, template, seed=seed)
    frame = cv2.add(frame, rng.integers(0, 12, frame.shape, dtype=np.uint8))
    for nms in (0, 20, float(rng.integers(1, 40))):
        _same_everywhere(frame, template, threshold=float(rng.uniform(0.3, 0.99)), nms_threshold=nms)


def test_one_hit_at_each_edge_is_not_refined_off_the_map():
    template = _textured(10, 10, seed=5)
    for place in ((0, 0), (290, 190), (0, 190), (290, 0), (145, 0)):
        _same_everywhere(_stamped([place], template), template, threshold=0.9)


def test_a_sprite_on_a_flat_frame_and_on_noise():
    sprite = cv2.imread(str(GAME_SPRITES / "ui.buttons.ok.png"), cv2.IMREAD_UNCHANGED)
    flat = np.zeros((100, 200, 3), np.uint8)
    noisy = np.random.default_rng(2).integers(0, 255, (100, 200, 3), dtype=np.uint8)
    noisy[30 : 30 + sprite.shape[0], 50 : 50 + sprite.shape[1]][sprite[..., 3] > 0] = sprite[..., :3][sprite[..., 3] > 0]
    for frame in (flat, noisy):
        for threshold in (0.0, 0.5, 0.9):
            _same_everywhere(frame, sprite, threshold=threshold)


def test_sizes_that_do_not_fit():
    template = _textured(30, 40, seed=7)
    small = np.zeros((20, 50, 3), np.uint8)
    narrow = np.zeros((50, 30, 3), np.uint8)
    for frame in (small, narrow):
        _same_everywhere(frame, template, threshold=0.5)
    frame = _stamped([(5, 5)], template)
    small_gray = np.zeros((20, 20), np.uint8)
    big_gray = cv2.cvtColor(_stamped([(60, 70)], template, size=(300, 400)), cv2.COLOR_BGR2GRAY)
    for gray in (small_gray, big_gray):
        assert typed(utils._multi_match_scored(frame, template, 0.9, gray)) == typed(
            legacy._multi_match_scored(frame, template, 0.9, gray)
        )


def test_nothing_to_match():
    template = _textured(5, 5, seed=1)
    frame = np.zeros((20, 20, 3), np.uint8)
    for side in (legacy, utils):
        assert side._multi_match_scored(None, template) == []
        assert side._multi_match_scored(frame, None) == []
        assert side.multi_match(frame, None) == []


def test_unscaled_calls_and_the_deprecated_alias(at_client, watched: dict[str, np.ndarray]):
    at_client((0.8, 0.8))
    frame = cv2.imread(str(FIXTURES / "lie_detector" / "starburst_neg_game_menu.jpg"))
    for template in watched.values():
        _same_everywhere(frame, template, threshold=0.7, scale=False)
        assert typed(utils.multi_match_scaled(frame, template, 0.7)) == typed(legacy.multi_match_scaled(frame, template, 0.7))


def test_a_bgr_sprite_without_alpha_fails_the_same_way():
    sprite = cv2.imread(str(ASSETS / "ui" / "dialog" / "revive.png"), cv2.IMREAD_COLOR)
    frame = np.zeros((200, 300, 3), np.uint8)
    for side in (legacy, utils):
        with pytest.raises(IndexError):
            side._multi_match_scored(frame, sprite, threshold=0.5)


# --- the grayscale cache ----------------------------------------------------------------------


@pytest.fixture
def cold_caches(monkeypatch):
    """Both grayscale caches as at start: legacy's holds (None, None), the adapter's nothing."""
    monkeypatch.setitem(legacy._gray_cache, "last", (None, None))
    utils._gray_cache.clear()
    yield
    utils._gray_cache.clear()


@pytest.mark.parametrize("side", [legacy, utils], ids=["legacy", "adapter"])
def test_a_new_frame_never_gets_the_gray_of_a_freed_one(side, cold_caches):
    # Each frame is freed before the next is made (#44). Only this side's cache may hold a frame,
    # so a cache that kept the id() and not the frame would hand a new frame at a reused id the
    # old grayscale. The test also shows that ids were in fact reused.
    ids = []
    for level in range(60):
        frame = np.full((40, 60, 3), level, np.uint8)
        ids.append(id(frame))
        assert side.get_gray_frame(frame)[0, 0] == level
        del frame
        gc.collect()
    assert len(set(ids)) < len(ids)


def test_the_same_frame_is_converted_once_and_a_view_is_another_frame():
    frame = cv2.imread(str(FULL_FRAMES[0]))
    for side in (legacy, utils):
        gray = side.get_gray_frame(frame)
        assert side.get_gray_frame(frame) is gray
        view = frame[: frame.shape[0] // 2]
        assert side.get_gray_frame(view) is not gray
        assert typed(side.get_gray_frame(view)) == typed(gray[: frame.shape[0] // 2])


# --- points of the outside review (2026-12-19) ------------------------------------------------


def _same_floats(first: tuple[float, float], second: tuple[float, float]) -> bool:
    """Equal pairs, NaN equal to NaN."""
    return repr(first) == repr(second)


NAN, INF = float("nan"), float("inf")
NEIGHBOURS = (
    (NAN, 0.9, 0.5),
    (0.5, 0.9, NAN),
    (NAN, NAN, NAN),
    (INF, 0.9, 0.5),
    (0.5, 0.9, -INF),
    (0.9, 0.9, 0.9),  # flat: no refinement
    (0.8, 0.9, 0.85),
)


@pytest.mark.parametrize("row", NEIGHBOURS, ids=str)
def test_the_sub_pixel_step_with_undefined_neighbours(row):
    # Legacy refined only when abs(denominator) > 1e-7: NaN fails that test and keeps the whole pixel.
    scores = np.full((3, 3), 0.1, np.float32)
    scores[1, :] = row
    scores[:, 1] = row
    old = legacy._subpixel_refine(scores, 1, 1)
    assert _same_floats(search.refine_peak(scores, 1, 1), old)


def test_unmasked_score_maps_are_finite_so_find_all_never_meets_a_nan():
    # The masked score map is scrubbed; OpenCV clamps the unmasked one. A sweep of flat and
    # nearly flat templates over flat and noisy pictures finds no NaN or infinity.
    rng = np.random.default_rng(0)
    for case in range(600):
        height, width = (int(v) for v in rng.integers(1, 12, 2))
        template = rng.integers(0, 256, (height, width)).astype(np.uint8)
        if case % 3 == 0:
            template[:] = template[0, 0]
        picture = np.zeros((40, 40), np.uint8)
        picture[int(rng.integers(0, 40)) :, int(rng.integers(0, 40)) :] = int(rng.integers(0, 256))
        assert np.isfinite(search.score_map(picture, template)).all()


def test_scale_template_of_none_does_not_read_the_window(monkeypatch):
    broken = types.SimpleNamespace(window=None)
    monkeypatch.setattr(config, "capture", broken, raising=False)
    monkeypatch.setattr(legacy.config, "capture", broken)
    assert legacy.scale_template(None) is None
    assert utils.scale_template(None) is None
    template = np.zeros((4, 4), np.uint8)
    for side in (legacy, utils):
        with pytest.raises(AttributeError):
            side.scale_template(template)  # a template with no window fails on both sides


def test_the_gray_of_no_frame(cold_caches):
    # Legacy's cache started as (None, None), so None came back as the gray of None until a real
    # frame had been converted; after that None reached cvtColor.
    assert legacy.get_gray_frame(None) is None
    assert utils.get_gray_frame(None) is None
    frame = np.zeros((4, 6, 3), np.uint8)
    for side in (legacy, utils):
        side.get_gray_frame(frame)
        with pytest.raises(cv2.error):
            side.get_gray_frame(None)


def test_typed_tells_lists_from_tuples():
    assert typed([(1, 2.0)]) != typed([[1, 2.0]])
    assert typed((1, 2.0)) != typed([1, 2.0])
    assert typed([(1, 2.0)]) == typed([(1, 2.0)])
