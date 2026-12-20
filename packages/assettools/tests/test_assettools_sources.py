"""Source finding, catalog classification and manifest building on synthetic images."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_assettools.catalog import (
    REVIEW_MIN_SCORE,
    Status,
    asset_id,
    build_entry,
    classify,
    load_catalog,
    state_siblings,
    to_toml,
)
from maple_assettools.manifest import build_manifest, read_origins
from maple_assettools.sources import (
    Relation,
    find_sources,
    load_template,
    name_match,
    name_tokens,
    relation_for,
    score_pair,
    sprite_pixels,
)
from maple_assettools.sprites import iter_sprites, read_png_header
from maple_contracts.assets import AssetManifest

RNG = np.random.default_rng(7)


def _write(path: Path, image: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(path), image)
    return path


def _button(color: tuple[int, int, int], size: tuple[int, int] = (40, 16)) -> np.ndarray:
    """A BGRA 'button': coloured body, white text stripes, transparent rounded corners."""
    w, h = size
    img = np.zeros((h, w, 4), np.uint8)
    img[..., :3] = color
    img[4:12:3, 6 : w - 6, :3] = 255
    img[..., 3] = 255
    img[0, 0, 3] = img[0, -1, 3] = img[-1, 0, 3] = img[-1, -1, 3] = 0
    return img


def _gem(size: int = 10) -> np.ndarray:
    """A small BGRA marker with a pattern unlike the buttons (purple diamond)."""
    img = np.zeros((size, size, 4), np.uint8)
    c = size // 2
    for y in range(size):
        for x in range(size):
            if abs(x - c) + abs(y - c) <= c:
                img[y, x] = (200, 60, 160, 255) if (x + y) % 2 else (255, 200, 240, 255)
    return img


def _screenshot_crop(sprite: np.ndarray, pad: int = 3) -> np.ndarray:
    """What a legacy template looks like: the sprite over noisy background, alpha flattened."""
    h, w = sprite.shape[:2]
    bg = RNG.integers(0, 80, (h + 2 * pad, w + 2 * pad, 3), dtype=np.uint8)
    alpha = sprite[..., 3:4].astype(np.float32) / 255.0
    region = bg[pad : pad + h, pad : pad + w].astype(np.float32)
    bg[pad : pad + h, pad : pad + w] = (sprite[..., :3] * alpha + region * (1 - alpha)).astype(np.uint8)
    return bg


@pytest.fixture
def wz_tree(tmp_path: Path) -> Path:
    root = tmp_path / "raw"
    blue, grey = (200, 120, 40), (128, 128, 128)
    _write(root / "UI/Basic.img/BtOK/normal/0.png", _button(blue))
    _write(root / "UI/Basic.img/BtOK/disabled/0.png", _button(grey))
    # pixel-identical twins under different names (the WZ reuses art like this)
    _write(root / "UI/Other.img/crack/0.png", _gem())
    _write(root / "UI/Other.img/rune/0.png", _gem())
    _write(root / "UI/Noise.img/big/0.png", RNG.integers(0, 255, (60, 90, 4), dtype=np.uint8))
    (root / "properties.tsv").write_text("UI\\Basic.img\\BtOK\\normal\\0\\origin\tvec\t-3,-4\n", encoding="utf-8")
    return root


def test_png_header_and_index(wz_tree: Path):
    assert read_png_header(wz_tree / "UI/Basic.img/BtOK/normal/0.png") == (40, 16, True)
    paths = {s.wz_path for s in iter_sprites(wz_tree)}
    assert "UI/Basic.img/BtOK/disabled/0" in paths


def test_finds_coloured_state_not_grey_twin(wz_tree: Path, tmp_path: Path):
    template_path = _write(tmp_path / "legacy/ok.png", _screenshot_crop(_button((200, 120, 40))))
    template = load_template(template_path)
    assert template is not None
    best = find_sources(template, iter_sprites(wz_tree))[0]
    assert best.sprite.wz_path == "UI/Basic.img/BtOK/normal/0"
    assert best.relation is Relation.SPRITE_IN_TEMPLATE
    assert best.score > 0.9
    assert best.color_score > 0.9


def test_name_breaks_pixel_identical_ties(wz_tree: Path, tmp_path: Path):
    template_path = _write(tmp_path / "legacy/rune.png", _screenshot_crop(_gem(), pad=1))
    template = load_template(template_path)
    assert template is not None
    best = find_sources(template, iter_sprites(wz_tree))[0]
    assert best.sprite.wz_path == "UI/Other.img/rune/0"


def test_name_tokens_and_match():
    assert name_tokens("other_player") == {"other", "player"}
    assert name_match({"rune"}, "Map/MapHelper.img/minimap/rune") == 1
    assert name_match({"rune"}, "Map/MapHelper.img/minimap/crack") == 0


def test_classify_thresholds_and_ids():
    assert classify(0.99, 0.95) is Status.WZ
    assert classify(0.99, 0.80) is Status.REVIEW
    assert classify(0.70, 0.99) is Status.LEGACY_SCREENSHOT
    assert asset_id("assets/ui/game/window/ardent/ardent-okay.png") == "ui.game.window.ardent.ardent_okay"


def test_state_siblings_only_same_element():
    cands = [{"wz_path": p} for p in ("UI/X.img/Bt/normal/0", "UI/X.img/Bt/mouseOver/0", "UI/Y.img/Bt/normal/0")]
    assert state_siblings("UI/X.img/Bt/normal/0", cands) == ["UI/X.img/Bt/mouseOver/0"]


def test_catalog_round_trip_and_manifest(wz_tree: Path, tmp_path: Path):
    repo = tmp_path
    assets = repo / "assets"
    legacy = _write(assets / "ui/buttons/ok.png", _screenshot_crop(_button((200, 120, 40))))
    weak = _write(assets / "ui/text/label.png", RNG.integers(0, 255, (12, 50, 3), dtype=np.uint8))
    report = {
        str(legacy): [{"wz_path": "UI/Basic.img/BtOK/normal/0", "score": 0.99, "color_score": 0.97}],
        str(weak): [{"wz_path": "UI/Noise.img/big/0", "score": 0.40, "color_score": 0.5}],
    }
    entries = [build_entry(p, c, repo) for p, c in report.items()]
    catalog = repo / "catalog.toml"
    catalog.write_text(to_toml(entries), encoding="utf-8")
    loaded = load_catalog(catalog)
    assert [(e.id, e.status) for e in loaded] == [
        ("ui.buttons.ok", Status.WZ),
        ("ui.text.label", Status.LEGACY_SCREENSHOT),
    ]

    manifest = build_manifest(loaded, assets, wz_tree, game_version="test")
    AssetManifest.model_validate_json(manifest.model_dump_json())
    by_id = manifest.by_id()
    assert by_id["ui.buttons.ok"].source == "wz"
    assert by_id["ui.buttons.ok"].origin == (-3, -4)
    assert (assets / by_id["ui.buttons.ok"].file).exists()
    assert by_id["ui.text.label"].source == "legacy_screenshot"


def test_manifest_prunes_stale_game_sprites(wz_tree: Path, tmp_path: Path):
    assets = tmp_path / "assets"
    legacy = _write(assets / "ui/buttons/ok.png", _screenshot_crop(_button((200, 120, 40))))
    stale = _write(assets / "game/ui.menu.demoted.png", _button((10, 20, 30)))
    entries = [
        build_entry(
            str(legacy), [{"wz_path": "UI/Basic.img/BtOK/normal/0", "score": 0.99, "color_score": 0.97}], tmp_path
        )
    ]
    manifest = build_manifest(entries, assets, wz_tree, game_version="test")
    assert not stale.exists()
    assert (assets / manifest.by_id()["ui.buttons.ok"].file).exists()
    assert legacy.exists()


SOFT_ALPHA = 96  # a half-transparent edge pixel: the game blends it over what lies behind


def _soft_sprite(seed: int, tint: tuple[int, int, int] = (60, 140, 220)) -> np.ndarray:
    """A BGRA sprite with a patterned opaque body and a soft one-pixel rim, like a button's edge."""
    h, w = 20, 44
    img = np.zeros((h, w, 4), np.uint8)
    pattern = np.random.default_rng(seed).integers(0, 2, (h // 4, w // 4), dtype=np.uint8)
    blocks = cv2.resize(pattern, (w, h), interpolation=cv2.INTER_NEAREST)
    shade = 0.35 + 0.65 * blocks[..., None].astype(np.float32)
    img[..., :3] = (np.array(tint, np.float32) * shade).astype(np.uint8)
    img[..., 3] = 255
    for edge in (img[0], img[-1], img[:, 0], img[:, -1]):
        edge[:, :3] = 230
        edge[:, 3] = SOFT_ALPHA
    return img


def _crop_over(sprite: np.ndarray, background: np.ndarray, x: int, y: int) -> np.ndarray:
    """A screenshot crop: ``sprite`` blended over ``background`` with its top-left at (x, y)."""
    crop = background.copy()
    h, w = sprite.shape[:2]
    alpha = sprite[..., 3:4].astype(np.float32) / 255.0
    region = crop[y : y + h, x : x + w].astype(np.float32)
    crop[y : y + h, x : x + w] = np.round(sprite[..., :3] * alpha + region * (1 - alpha)).astype(np.uint8)
    return crop


def _backgrounds() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(11)
    shape = (26, 50, 3)
    return {
        "bright": rng.integers(200, 256, shape, dtype=np.uint8),
        "dark": rng.integers(0, 40, shape, dtype=np.uint8),
    }


@pytest.fixture
def soft_tree(tmp_path: Path) -> Path:
    root = tmp_path / "raw"
    _write(root / "UI/Soft.img/BtOK/normal/0.png", _soft_sprite(seed=1))
    _write(root / "UI/Soft.img/BtOK/disabled/0.png", _soft_sprite(seed=1, tint=(150, 150, 150)))
    _write(root / "UI/Soft.img/BtNo/normal/0.png", _soft_sprite(seed=2))
    return root


@pytest.mark.parametrize("background", ["bright", "dark"])
def test_a_soft_edged_sprite_scores_high_on_any_background(soft_tree: Path, tmp_path: Path, background: str):
    crop = _crop_over(_soft_sprite(seed=1), _backgrounds()[background], 3, 3)
    template = load_template(_write(tmp_path / "legacy/ok.png", crop))
    assert template is not None
    ranked = find_sources(template, iter_sprites(soft_tree))
    best = ranked[0]
    assert best.sprite.wz_path == "UI/Soft.img/BtOK/normal/0"
    assert best.score > 0.99  # every opaque pixel is the sprite's own
    assert best.color_score > 0.99
    assert best.offset == (3, 3)
    disabled = next(c for c in ranked if c.sprite.wz_path.endswith("disabled/0"))
    assert disabled.color_score < best.color_score - 0.1  # colour still tells the states apart


def _framed_sprite(seed: int) -> np.ndarray:
    """A BGRA sprite with a plain patterned body inside a wide, striped, half-transparent frame."""
    h, w, frame_px = 20, 44, 3
    img = np.zeros((h, w, 4), np.uint8)
    pattern = np.random.default_rng(seed).integers(0, 2, (h // 4, w // 4), dtype=np.uint8)
    blocks = cv2.resize(pattern, (w, h), interpolation=cv2.INTER_NEAREST)
    img[..., :3] = (100 + 40 * blocks)[..., None]
    img[..., 3] = 255
    frame = np.ones((h, w), bool)
    frame[frame_px:-frame_px, frame_px:-frame_px] = False
    stripes = np.where((np.arange(w) // 2) % 2 == 0, 255, 0).astype(np.uint8)
    img[frame, :3] = np.broadcast_to(stripes[None, :, None], (h, w, 3))[frame]
    img[frame, 3] = 200
    return img


@pytest.mark.parametrize("background", ["bright", "dark"])
def test_a_wrong_sprite_in_the_same_frame_stays_low(tmp_path: Path, background: str):
    # the frames are equal and the bodies are not: only the soft frame could make it match
    root = tmp_path / "raw"
    _write(root / "UI/Frame.img/BtNo/0.png", _framed_sprite(seed=2))
    crop = _crop_over(_framed_sprite(seed=1), _backgrounds()[background], 3, 3)
    template = load_template(_write(tmp_path / "legacy/ok.png", crop))
    assert template is not None
    candidate = score_pair(template, next(iter_sprites(root)), Relation.SPRITE_IN_TEMPLATE)
    assert candidate is not None
    assert candidate.score < REVIEW_MIN_SCORE


def test_a_mostly_transparent_sprite_is_still_refused(tmp_path: Path):
    glow = np.zeros((30, 30, 4), np.uint8)
    glow[..., :3] = 200
    glow[..., 3] = 128  # visible, but blended with whatever lies behind
    glow[10:20, 10:20, 3] = 255  # an opaque core of 11%
    glow[12:18, 12:18, :3] = 40
    root = tmp_path / "raw"
    _write(root / "UI/Glow.img/0.png", glow)
    crop = _crop_over(glow, np.zeros((34, 34, 3), np.uint8), 2, 2)
    template = load_template(_write(tmp_path / "legacy/glow.png", crop))
    assert template is not None
    sprite = next(iter_sprites(root))
    assert relation_for(template, sprite) is Relation.SPRITE_IN_TEMPLATE
    assert score_pair(template, sprite, Relation.SPRITE_IN_TEMPLATE) is None


def test_a_small_opaque_core_does_not_match_part_of_a_bigger_button(tmp_path: Path):
    # an arrow or a digit: soft all round, its opaque core a small part of the crop
    button = np.random.default_rng(5).integers(0, 256, (24, 40, 3), dtype=np.uint8)
    template = load_template(_write(tmp_path / "legacy/button.png", button))
    assert template is not None
    arrow = np.zeros((20, 20, 4), np.uint8)
    arrow[..., :3] = button[2:22, 2:22]
    arrow[..., 3] = SOFT_ALPHA
    arrow[5:15, 5:15, 3] = 255  # 25% of the sprite, 10% of the crop, equal to the crop there
    root = tmp_path / "raw"
    _write(root / "UI/Arrow.img/0.png", arrow)
    sprite = next(iter_sprites(root))
    assert relation_for(template, sprite) is Relation.SPRITE_IN_TEMPLATE
    assert score_pair(template, sprite, Relation.SPRITE_IN_TEMPLATE) is None


def test_a_sprite_whose_shape_is_in_its_alpha_is_scored_on_its_visible_pixels(tmp_path: Path):
    # white text: every opaque pixel is the same white, the letters are in the alpha
    text = np.zeros((16, 40, 4), np.uint8)
    text[..., :3] = 255
    shape = np.random.default_rng(3).integers(0, 2, (4, 10), dtype=np.uint8)
    text[..., 3] = cv2.resize(shape, (40, 16), interpolation=cv2.INTER_NEAREST) * 255
    text[::4, :, 3] = np.minimum(text[::4, :, 3], SOFT_ALPHA)
    root = tmp_path / "raw"
    _write(root / "UI/Text.img/loading.png", text)
    crop = _crop_over(text, np.random.default_rng(4).integers(0, 30, (20, 44, 3), dtype=np.uint8), 2, 2)
    template = load_template(_write(tmp_path / "legacy/loading.png", crop))
    assert template is not None
    best = find_sources(template, iter_sprites(root))[0]
    assert best.offset == (2, 2)
    assert best.score > 0.95  # on a dark background, as before


def test_a_sprite_with_no_opaque_pixel_is_scored_on_its_visible_pixels(tmp_path: Path):
    veil = np.random.default_rng(6).integers(0, 256, (12, 12, 4), dtype=np.uint8)
    veil[..., 3] = SOFT_ALPHA
    veil[0, :, 3] = 0
    pixels = sprite_pixels(_write(tmp_path / "raw/UI/Veil.img/0.png", veil))
    assert pixels is not None
    assert pixels.min_cover == 0.0  # the old measure: no share of the crop is asked of it
    assert np.count_nonzero(pixels.mask) == 11 * 12  # every visible pixel counts


def test_a_sprite_of_one_colour_gets_a_number_for_a_score(tmp_path: Path):
    # nothing to correlate: the matcher divides by zero, and the score must still be a number below a match
    flat = np.full((12, 12, 4), 255, np.uint8)
    root = tmp_path / "raw"
    _write(root / "UI/Flat.img/0.png", flat)
    crop = np.random.default_rng(7).integers(0, 256, (14, 14, 3), dtype=np.uint8)
    template = load_template(_write(tmp_path / "legacy/flat.png", crop))
    assert template is not None
    candidate = score_pair(template, next(iter_sprites(root)), Relation.SPRITE_IN_TEMPLATE)
    assert candidate is not None
    assert np.isfinite(candidate.score)
    assert candidate.score < REVIEW_MIN_SCORE


def test_read_origins_ignores_non_origin_rows(tmp_path: Path):
    tsv = tmp_path / "properties.tsv"
    tsv.write_text("A\\b\\origin\tvec\t1,2\nA\\b\\z\tInt32\t3\nA\\c\tPNG\t4x4\n", encoding="utf-8")
    assert read_origins(tsv) == {"A/b": (1, 2)}
