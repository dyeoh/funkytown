"""The asset registry: images served only when their file is the one the manifest pins."""

from __future__ import annotations

import hashlib
import struct
import zlib
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_contracts.assets import AssetEntry, AssetManifest
from maple_vision.assets.registry import (
    MANIFEST_NAME,
    AssetError,
    AssetFault,
    AssetProblem,
    AssetRegistry,
    Decode,
)

SPRITE = "ui.test.sprite"  # BGRA, like a WZ sprite
CROP = "ui.test.crop"  # BGR, like a screenshot crop
GRAY = "ui.test.gray"  # one channel


def _sprite() -> np.ndarray:
    bgra = np.random.default_rng(0).integers(0, 255, (12, 30, 4), dtype=np.uint8)
    bgra[0, 0, 3] = 0
    return bgra


def _crop() -> np.ndarray:
    return np.random.default_rng(1).integers(0, 255, (9, 14, 3), dtype=np.uint8)


def _gray() -> np.ndarray:
    return np.random.default_rng(2).integers(0, 255, (5, 7), dtype=np.uint8)


def _entry(assets: Path, asset_id: str, stored: str, **changes: object) -> AssetEntry:
    """The entry ``maple-assets extract`` would write for the file ``stored``, with ``changes`` applied."""
    image = cv2.imread(str(assets / stored), cv2.IMREAD_UNCHANGED)
    assert image is not None
    fields: dict[str, object] = {
        "id": asset_id,
        "wz_path": "",
        "file": stored,
        "sha256": hashlib.sha256((assets / stored).read_bytes()).hexdigest(),
        "width": image.shape[1],
        "height": image.shape[0],
        "has_alpha": image.ndim == 3 and image.shape[2] == 4,
    }
    fields.update(changes)
    return AssetEntry.model_validate(fields)


def _manifest(entries: list[AssetEntry]) -> AssetManifest:
    return AssetManifest(extracted_at=datetime(2026, 12, 19, tzinfo=UTC), entries=entries)


@pytest.fixture
def assets(tmp_path: Path) -> Path:
    """An assets folder with a sprite, a crop and a gray picture, and its manifest."""
    (tmp_path / "game").mkdir()
    (tmp_path / "ui").mkdir()
    cv2.imwrite(str(tmp_path / "game" / f"{SPRITE}.png"), _sprite())
    cv2.imwrite(str(tmp_path / "ui" / "crop.png"), _crop())
    cv2.imwrite(str(tmp_path / "ui" / "gray.png"), _gray())
    entries = [
        _entry(tmp_path, SPRITE, f"game/{SPRITE}.png"),
        _entry(tmp_path, CROP, "ui/crop.png"),
        _entry(tmp_path, GRAY, "ui/gray.png"),
    ]
    (tmp_path / MANIFEST_NAME).write_text(_manifest(entries).model_dump_json(indent=2), encoding="utf-8")
    return tmp_path


def _registry_with(assets: Path, *entries: AssetEntry) -> AssetRegistry:
    return AssetRegistry(assets, _manifest(list(entries)))


def _fault(error: pytest.ExceptionInfo[AssetError]) -> list[tuple[str, AssetFault]]:
    return [(problem.asset_id, problem.fault) for problem in error.value.problems]


# --- serving --------------------------------------------------------------------------------


def test_a_sprite_is_served_with_its_alpha_exactly_as_stored(assets: Path):
    image = AssetRegistry.from_dir(assets).load(SPRITE)
    assert image.dtype == np.uint8
    assert image.shape == (12, 30, 4)
    assert np.array_equal(image, _sprite())


def test_each_image_is_served_as_opencv_reads_the_file(assets: Path):
    registry = AssetRegistry.from_dir(assets)
    for asset_id, file in ((SPRITE, f"game/{SPRITE}.png"), (CROP, "ui/crop.png"), (GRAY, "ui/gray.png")):
        expected = cv2.imread(str(assets / file), cv2.IMREAD_UNCHANGED)
        served = registry.load(asset_id)
        assert served.dtype == expected.dtype
        assert served.shape == expected.shape
        assert served.tobytes() == expected.tobytes()


def test_each_load_hands_back_a_new_array_the_caller_owns(assets: Path):
    registry = AssetRegistry.from_dir(assets)
    first = registry.load(SPRITE)
    first[:] = 0
    second = registry.load(SPRITE)
    assert second is not first
    assert second.flags.writeable
    assert np.array_equal(second, _sprite())


def test_an_entry_and_its_path_come_from_the_manifest(assets: Path):
    registry = AssetRegistry.from_dir(assets)
    assert registry.entry(CROP).file == "ui/crop.png"
    assert registry.path(CROP) == assets / "ui" / "crop.png"
    assert SPRITE in registry
    assert "ui.test.other" not in registry
    assert None not in registry


# --- decoding and file names ---------------------------------------------------------------


FILES = ((SPRITE, f"game/{SPRITE}.png"), (CROP, "ui/crop.png"), (GRAY, "ui/gray.png"))


@pytest.mark.parametrize("decode", list(Decode), ids=lambda d: d.name)
def test_each_decoding_is_what_imread_gives_with_the_same_flag(assets: Path, decode: Decode):
    registry = AssetRegistry.from_dir(assets)
    for asset_id, file in FILES:
        expected = cv2.imread(str(assets / file), int(decode))
        served = registry.load(asset_id, decode=decode)
        assert served.dtype == expected.dtype
        assert served.shape == expected.shape
        assert served.strides == expected.strides
        assert served.tobytes() == expected.tobytes()


def test_the_flags_are_opencvs():
    assert (int(Decode.AS_STORED), int(Decode.GRAY), int(Decode.COLOUR)) == (
        cv2.IMREAD_UNCHANGED,
        cv2.IMREAD_GRAYSCALE,
        cv2.IMREAD_COLOR,
    )


def test_a_gray_load_still_checks_the_file_as_stored(assets: Path):
    path = assets / "game" / f"{SPRITE}.png"
    path.write_bytes(path.read_bytes() + b"\0")
    with pytest.raises(AssetError) as error:
        AssetRegistry.from_dir(assets).load(SPRITE, decode=Decode.GRAY)
    assert _fault(error) == [(SPRITE, AssetFault.CHANGED)]


def test_a_gray_load_still_checks_the_stored_alpha(assets: Path):
    registry = _registry_with(assets, _entry(assets, SPRITE, f"game/{SPRITE}.png", has_alpha=False))
    with pytest.raises(AssetError) as error:
        registry.load(SPRITE, decode=Decode.GRAY)
    assert _fault(error) == [(SPRITE, AssetFault.SIZE)]


def test_a_gray_load_of_a_sprite_pinned_with_alpha_is_one_channel(assets: Path):
    image = AssetRegistry.from_dir(assets).load(SPRITE, decode=Decode.GRAY)
    assert image.shape == (12, 30)


def test_a_colour_load_of_a_gray_picture_has_three_channels(assets: Path):
    image = AssetRegistry.from_dir(assets).load(GRAY, decode=Decode.COLOUR)
    assert image.shape == (5, 7, 3)


def test_a_16_bit_picture_is_unreadable_in_every_decoding(assets: Path):
    cv2.imwrite(str(assets / "ui" / "deep.png"), np.full((4, 4), 1000, np.uint16))
    registry = _pin_bytes(assets, "ui/deep.png", (assets / "ui" / "deep.png").read_bytes())
    for decode in Decode:
        with pytest.raises(AssetError) as error:
            registry.load(CROP, decode=decode)
        assert _fault(error) == [(CROP, AssetFault.UNREADABLE)]


def test_the_entry_for_a_file_is_found_by_its_exact_name(assets: Path):
    registry = AssetRegistry.from_dir(assets)
    for asset_id, file in FILES:
        entry = registry.entry_for_file(file)
        assert entry is not None
        assert entry.id == asset_id
    for other in ("UI/crop.png", "./ui/crop.png", "ui\\crop.png", "ui//crop.png", "crop.png", "", "ui/crop.png "):
        assert registry.entry_for_file(other) is None


def test_two_entries_for_one_file_give_the_first(assets: Path):
    first = _entry(assets, CROP, "ui/crop.png")
    second = _entry(assets, "ui.test.again", "ui/crop.png")
    found = _registry_with(assets, first, second).entry_for_file("ui/crop.png")
    assert found is not None
    assert found.id == CROP


# --- faults ---------------------------------------------------------------------------------


def test_an_id_not_in_the_manifest_is_unknown(assets: Path):
    registry = AssetRegistry.from_dir(assets)
    for asset_id in ("ui.test.other", "", "UI.TEST.SPRITE", f"game/{SPRITE}"):
        with pytest.raises(AssetError) as error:
            registry.load(asset_id)
        assert _fault(error) == [(asset_id, AssetFault.UNKNOWN)]
    with pytest.raises(AssetError) as error:
        registry.path("ui.test.other")
    assert _fault(error) == [("ui.test.other", AssetFault.UNKNOWN)]


def test_none_as_an_id_is_unknown(assets: Path):
    with pytest.raises(AssetError) as error:
        AssetRegistry.from_dir(assets).load(None)  # type: ignore[arg-type] (a legacy caller may pass None)
    assert _fault(error) == [("None", AssetFault.UNKNOWN)]


def test_a_missing_file_is_missing(assets: Path):
    (assets / "ui" / "crop.png").unlink()
    with pytest.raises(AssetError) as error:
        AssetRegistry.from_dir(assets).load(CROP)
    assert _fault(error) == [(CROP, AssetFault.MISSING)]
    assert "ui/crop.png" in str(error.value)


def test_a_file_under_a_missing_folder_is_missing(assets: Path):
    registry = _registry_with(assets, _entry(assets, CROP, "ui/crop.png", file="nowhere/crop.png"))
    with pytest.raises(AssetError) as error:
        registry.load(CROP)
    assert _fault(error) == [(CROP, AssetFault.MISSING)]


def test_a_changed_file_is_changed_even_when_it_still_decodes(assets: Path):
    path = assets / "game" / f"{SPRITE}.png"
    path.write_bytes(path.read_bytes() + b"\0")  # trailing bytes: the picture is the same
    assert cv2.imread(str(path), cv2.IMREAD_UNCHANGED) is not None
    with pytest.raises(AssetError) as error:
        AssetRegistry.from_dir(assets).load(SPRITE)
    assert _fault(error) == [(SPRITE, AssetFault.CHANGED)]


def test_a_redrawn_file_is_changed(assets: Path):
    redrawn = _crop()
    redrawn[0, 0] ^= 1
    cv2.imwrite(str(assets / "ui" / "crop.png"), redrawn)
    with pytest.raises(AssetError) as error:
        AssetRegistry.from_dir(assets).load(CROP)
    assert _fault(error) == [(CROP, AssetFault.CHANGED)]


@pytest.mark.parametrize(
    "changes",
    [{"width": 31}, {"height": 11}, {"has_alpha": False}],
    ids=["width", "height", "alpha"],
)
def test_a_size_or_alpha_unlike_the_manifest_is_a_size_fault(assets: Path, changes: dict[str, object]):
    registry = _registry_with(assets, _entry(assets, SPRITE, f"game/{SPRITE}.png", **changes))
    with pytest.raises(AssetError) as error:
        registry.load(SPRITE)
    assert _fault(error) == [(SPRITE, AssetFault.SIZE)]


def test_a_picture_without_alpha_pinned_with_alpha_is_a_size_fault(assets: Path):
    registry = _registry_with(assets, _entry(assets, CROP, "ui/crop.png", has_alpha=True))
    with pytest.raises(AssetError) as error:
        registry.load(CROP)
    assert _fault(error) == [(CROP, AssetFault.SIZE)]


def _pin_bytes(assets: Path, file: str, data: bytes) -> AssetRegistry:
    """A registry pinning ``data`` written to ``file``, which is not a picture."""
    (assets / file).write_bytes(data)
    entry = AssetEntry(
        id=CROP,
        wz_path="",
        file=file,
        sha256=hashlib.sha256(data).hexdigest(),
        width=1,
        height=1,
        source="legacy_screenshot",
    )
    return _registry_with(assets, entry)


@pytest.mark.parametrize("data", [b"", b"not a picture"], ids=["empty", "garbage"])
def test_a_pinned_file_that_does_not_decode_is_unreadable(assets: Path, data: bytes):
    registry = _pin_bytes(assets, "ui/broken.png", data)
    with pytest.raises(AssetError) as error:
        registry.load(CROP)
    assert _fault(error) == [(CROP, AssetFault.UNREADABLE)]


def test_a_16_bit_picture_is_unreadable(assets: Path):
    cv2.imwrite(str(assets / "ui" / "deep.png"), np.full((4, 4), 1000, np.uint16))
    data = (assets / "ui" / "deep.png").read_bytes()
    registry = _pin_bytes(assets, "ui/deep.png", data)
    with pytest.raises(AssetError) as error:
        registry.load(CROP)
    assert _fault(error) == [(CROP, AssetFault.UNREADABLE)]


def test_a_folder_in_place_of_the_file_is_unreadable(assets: Path):
    (assets / "ui" / "crop.png").unlink()
    (assets / "ui" / "crop.png").mkdir()
    with pytest.raises(AssetError) as error:
        AssetRegistry.from_dir(assets).load(CROP)
    assert _fault(error) == [(CROP, AssetFault.UNREADABLE)]


def _png_header(width: int, height: int) -> bytes:
    """A PNG that claims ``width`` x ``height``: OpenCV refuses it by raising, not with None."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\0")) + chunk(b"IEND", b"")


def test_a_pinned_picture_opencv_refuses_by_raising_is_unreadable(assets: Path):
    registry = _pin_bytes(assets, "ui/huge.png", _png_header(100_000, 100_000))
    with pytest.raises(cv2.error):
        cv2.imdecode(np.frombuffer(_png_header(100_000, 100_000), np.uint8), cv2.IMREAD_UNCHANGED)
    with pytest.raises(AssetError) as error:
        registry.load(CROP)
    assert _fault(error) == [(CROP, AssetFault.UNREADABLE)]
    with pytest.raises(AssetError) as error:
        registry.require([CROP])
    assert _fault(error) == [(CROP, AssetFault.UNREADABLE)]


def test_a_truncated_png_is_unreadable(assets: Path):
    data = (assets / "game" / f"{SPRITE}.png").read_bytes()
    registry = _pin_bytes(assets, "ui/truncated.png", data[: len(data) // 2])
    with pytest.raises(AssetError) as error:
        registry.load(CROP)
    assert _fault(error) == [(CROP, AssetFault.UNREADABLE)]


def test_an_emptied_file_is_changed(assets: Path):
    (assets / "ui" / "crop.png").write_bytes(b"")
    with pytest.raises(AssetError) as error:
        AssetRegistry.from_dir(assets).load(CROP)
    assert _fault(error) == [(CROP, AssetFault.CHANGED)]


def test_a_redrawn_picture_of_another_size_pinned_again_is_a_size_fault(assets: Path):
    stale = _entry(assets, CROP, "ui/crop.png")
    cv2.imwrite(str(assets / "ui" / "crop.png"), np.zeros((9, 15, 3), np.uint8))
    sha256 = hashlib.sha256((assets / "ui" / "crop.png").read_bytes()).hexdigest()
    registry = _registry_with(assets, stale.model_copy(update={"sha256": sha256}))
    with pytest.raises(AssetError) as error:
        registry.load(CROP)
    assert _fault(error) == [(CROP, AssetFault.SIZE)]


def test_a_file_that_cannot_be_read_is_unreadable(assets: Path, monkeypatch: pytest.MonkeyPatch):
    def refuse(_path: Path) -> bytes:
        raise PermissionError("denied")

    registry = AssetRegistry(assets, _manifest([_entry(assets, CROP, "ui/crop.png")]))
    monkeypatch.setattr(Path, "read_bytes", refuse)
    with pytest.raises(AssetError) as error:
        registry.load(CROP)
    assert _fault(error) == [(CROP, AssetFault.UNREADABLE)]


def test_a_file_name_with_a_null_character_is_unreadable(assets: Path):
    registry = _registry_with(assets, _entry(assets, CROP, "ui/crop.png", file="ui/crop\0.png"))
    with pytest.raises(AssetError) as error:
        registry.load(CROP)
    assert _fault(error) == [(CROP, AssetFault.UNREADABLE)]


@pytest.mark.parametrize("file", ["../outside.png", "game/../../outside.png"])
def test_a_file_above_the_assets_folder_is_refused(tmp_path: Path, file: str):
    assets = tmp_path / "assets"
    assets.mkdir()
    cv2.imwrite(str(tmp_path / "outside.png"), _crop())
    entry = _entry(tmp_path, CROP, "outside.png", file=file)
    with pytest.raises(AssetError) as error:
        _registry_with(assets, entry).load(CROP)
    assert _fault(error) == [(CROP, AssetFault.OUTSIDE)]


def test_an_absolute_file_is_refused(tmp_path: Path):
    assets = tmp_path / "assets"
    assets.mkdir()
    cv2.imwrite(str(tmp_path / "outside.png"), _crop())
    entry = _entry(tmp_path, CROP, "outside.png", file=(tmp_path / "outside.png").as_posix())
    with pytest.raises(AssetError) as error:
        _registry_with(assets, entry).load(CROP)
    assert _fault(error) == [(CROP, AssetFault.OUTSIDE)]


def test_a_link_out_of_the_assets_folder_is_refused(tmp_path: Path):
    assets = tmp_path / "assets"
    assets.mkdir()
    cv2.imwrite(str(tmp_path / "outside.png"), _crop())
    try:
        (assets / "link.png").symlink_to(tmp_path / "outside.png")
    except OSError:
        pytest.skip("this machine cannot make symbolic links (Windows without Developer Mode)")
    entry = _entry(assets, CROP, "link.png")
    with pytest.raises(AssetError) as error:
        _registry_with(assets, entry).load(CROP)
    assert _fault(error) == [(CROP, AssetFault.OUTSIDE)]


def test_a_link_loop_is_unreadable(assets: Path):
    try:
        (assets / "a.png").symlink_to(assets / "b.png")
        (assets / "b.png").symlink_to(assets / "a.png")
    except OSError:
        pytest.skip("this machine cannot make symbolic links (Windows without Developer Mode)")
    registry = _registry_with(assets, _entry(assets, CROP, "ui/crop.png", file="a.png"))
    with pytest.raises(AssetError) as error:
        registry.load(CROP)
    assert _fault(error) == [(CROP, AssetFault.UNREADABLE)]


def test_a_dot_dot_that_stays_inside_the_folder_is_served(assets: Path):
    registry = _registry_with(assets, _entry(assets, CROP, "ui/crop.png", file="game/../ui/crop.png"))
    assert registry.load(CROP).shape == (9, 14, 3)


# --- require --------------------------------------------------------------------------------


def test_require_passes_when_every_asset_verifies(assets: Path):
    AssetRegistry.from_dir(assets).require([SPRITE, CROP, GRAY])


def test_require_of_nothing_passes(assets: Path):
    AssetRegistry.from_dir(assets).require([])
    AssetRegistry(assets, _manifest([])).require(())


def test_require_names_every_problem_once_in_the_order_given(assets: Path):
    (assets / "ui" / "crop.png").unlink()
    path = assets / "game" / f"{SPRITE}.png"
    path.write_bytes(path.read_bytes() + b"\0")
    registry = AssetRegistry.from_dir(assets)
    with pytest.raises(AssetError) as error:
        registry.require([SPRITE, GRAY, "ui.test.other", CROP, SPRITE])
    assert _fault(error) == [
        (SPRITE, AssetFault.CHANGED),
        ("ui.test.other", AssetFault.UNKNOWN),
        (CROP, AssetFault.MISSING),
    ]
    message = str(error.value)
    for asset_id in (SPRITE, "ui.test.other", CROP):
        assert asset_id in message


def test_require_reads_an_iterator_once(assets: Path):
    AssetRegistry.from_dir(assets).require(iter([SPRITE, CROP]))


def test_a_problem_reads_as_id_fault_and_detail():
    problem = AssetProblem("ui.a", AssetFault.MISSING, "no file game/ui.a.png")
    assert str(problem) == "ui.a: missing (no file game/ui.a.png)"
    assert str(AssetError([problem])) == "ui.a: missing (no file game/ui.a.png)"


# --- the manifest ---------------------------------------------------------------------------


def test_a_folder_without_a_manifest_raises_os_error(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        AssetRegistry.from_dir(tmp_path)


@pytest.mark.parametrize("text", ["", "{}", "not json", '{"schema_version": 2, "entries": []}'])
def test_a_manifest_that_is_not_one_raises_value_error(tmp_path: Path, text: str):
    (tmp_path / MANIFEST_NAME).write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="AssetManifest"):
        AssetRegistry.from_dir(tmp_path)


def test_a_manifest_with_a_repeated_id_is_refused(assets: Path):
    entry = _entry(assets, CROP, "ui/crop.png")
    with pytest.raises(ValueError, match="duplicate asset id"):
        AssetRegistry(assets, _manifest([entry, entry]))


def test_a_manifest_that_is_a_folder_raises_os_error(tmp_path: Path):
    (tmp_path / MANIFEST_NAME).mkdir()
    with pytest.raises(OSError):  # noqa: PT011 (the platform picks the subclass)
        AssetRegistry.from_dir(tmp_path)


def test_a_manifest_that_is_not_utf8_raises_value_error(tmp_path: Path):
    (tmp_path / MANIFEST_NAME).write_bytes(b"\xff\xfe{")
    with pytest.raises(ValueError, match="AssetManifest"):
        AssetRegistry.from_dir(tmp_path)


def test_a_manifest_file_with_a_repeated_id_is_refused(assets: Path):
    entry = _entry(assets, CROP, "ui/crop.png")
    (assets / MANIFEST_NAME).write_text(_manifest([entry, entry]).model_dump_json(), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate asset id"):
        AssetRegistry.from_dir(assets)


def test_files_are_not_read_until_asked_for(assets: Path):
    for path in (assets / "game").iterdir():
        path.unlink()
    registry = AssetRegistry.from_dir(assets)
    assert registry.load(CROP).shape == (9, 14, 3)
