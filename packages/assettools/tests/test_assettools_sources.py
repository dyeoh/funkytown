"""Source finding, catalog classification and manifest building on synthetic images."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_assettools.catalog import Status, asset_id, build_entry, classify, load_catalog, state_siblings, to_toml
from maple_assettools.manifest import build_manifest, read_origins
from maple_assettools.sources import Relation, find_sources, load_template, name_match, name_tokens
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


def test_read_origins_ignores_non_origin_rows(tmp_path: Path):
    tsv = tmp_path / "properties.tsv"
    tsv.write_text("A\\b\\origin\tvec\t1,2\nA\\b\\z\tInt32\t3\nA\\c\tPNG\t4x4\n", encoding="utf-8")
    assert read_origins(tsv) == {"A/b": (1, 2)}
