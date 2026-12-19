"""The rune network: decoding, the read, and the checks before a model is used (stand-in networks only)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.manifest import ModelError, ModelFault
from maple_solver.rune import network
from maple_solver.rune.network import (
    RuneNetwork,
    RuneSettings,
    decode,
    detect,
    forward,
    is_colour_picture,
    left_to_right,
    load_rune_network,
    read_settings,
)

META = {
    "model": "net.onnx",
    "input": 416,
    "classes": ["up", "down", "left", "right"],
    "anchors": [[10, 13], [16, 30], [33, 23], [30, 61], [62, 45], [59, 119], [116, 90], [156, 198], [373, 326]],
    "masks": [[6, 7, 8]],
    "scale_xy": [1.05],
    "outputs": ["head32"],
    "conf": 0.4,
    "nms": 0.6,
}
FIELDS = 5 + len(META["classes"])
OFF, ON = -20.0, 20.0
CROP_SHAPE = (228, 576, 3)


def _settings(**changes: object) -> RuneSettings:
    meta = dict(META, **changes)
    return RuneSettings(
        model=meta["model"],
        input_px=meta["input"],
        classes=meta["classes"],
        anchors=meta["anchors"],
        masks=meta["masks"],
        scale_xy=meta["scale_xy"],
        outputs=meta["outputs"],
        conf=meta["conf"],
        nms=meta["nms"],
    )


def _head(cells, grid=13):
    """One raw output with nothing in it but CELLS: [(anchor, row, col, class index)], each a sure arrow."""
    head = np.full((3 * FIELDS, grid, grid), OFF, np.float32)
    for anchor, row, col, index in cells:
        base = anchor * FIELDS
        head[base : base + 4, row, col] = 0.0  # centred in its cell, the anchor's own size
        head[base + 4, row, col] = ON
        head[base + 5 + index, row, col] = ON
    return head


class _Net:
    """A network that answers with fixed outputs and remembers its input."""

    def __init__(self, cells=()):
        self.blob = None
        self.cells = list(cells)
        self.forwards = 0

    def setInput(self, blob):
        self.blob = blob

    def forward(self, names):
        self.forwards += 1
        return [_head(self.cells)[None] for _name in names]


# --- decode ----------------------------------------------------------------------------------


def test_decode_places_a_box_by_its_cell_and_anchor():
    boxes, scores = decode([_head([(1, 5, 7, 2)])], _settings())
    best = int(scores.max(axis=1).argmax())
    x1, y1, x2, y2 = boxes[best]
    assert scores[best].argmax() == 2
    assert scores[best, 2] > 0.99
    assert (x1 + x2) / 2 == pytest.approx(7.5 / 13, abs=1e-5)
    assert (y1 + y2) / 2 == pytest.approx(5.5 / 13, abs=1e-5)
    assert x2 - x1 == pytest.approx(156 / 416, abs=1e-5)  # anchor 7 of the mask [6, 7, 8]
    assert y2 - y1 == pytest.approx(198 / 416, abs=1e-5)


def test_decode_stretches_the_centre_by_scale_xy():
    head = _head([(0, 2, 3, 0)])
    head[0:2, 2, 3] = 1.0  # off the cell's middle: scale_xy now matters
    boxes, scores = decode([head], _settings())
    x1, y1, x2, y2 = boxes[int(scores.max(axis=1).argmax())]
    scale = META["scale_xy"][0]
    offset = 1 / (1 + np.exp(-1.0)) * scale - 0.5 * (scale - 1)
    assert (x1 + x2) / 2 == pytest.approx((3 + offset) / 13, abs=1e-5)
    assert (y1 + y2) / 2 == pytest.approx((2 + offset) / 13, abs=1e-5)
    assert offset != pytest.approx(1 / (1 + np.exp(-1.0)), abs=1e-3)


def test_decode_gives_every_anchor_of_every_cell_a_row():
    heads = [_head([], grid=52), _head([], grid=26), _head([])]
    settings = _settings(masks=[[0, 1, 2], [3, 4, 5], [6, 7, 8]], scale_xy=[1.2, 1.1, 1.05], outputs=["a", "b", "c"])
    boxes, scores = decode(heads, settings)
    assert boxes.shape == (3 * (52 * 52 + 26 * 26 + 13 * 13), 4)
    assert scores.shape == (len(boxes), 4)
    assert scores.max() < 1e-6
    assert boxes.dtype == np.float32
    assert scores.dtype == np.float32


def test_decode_survives_extreme_outputs():
    head = _head([(0, 0, 0, 0)])
    head[2:4, 0, 0] = 1e6  # a width and height that would overflow exp()
    boxes, scores = decode([head], _settings())
    assert np.isfinite(boxes).all()
    assert np.isfinite(scores).all()


# --- detect and order ------------------------------------------------------------------------


def _boxes(*rows):
    """(boxes, scores) from rows of (x1, class index, confidence); every box is 0.1 wide and high."""
    boxes = np.array([[x, 0.4, x + 0.1, 0.5] for x, _index, _conf in rows], np.float32)
    scores = np.zeros((len(rows), 4), np.float32)
    for k, (_x, index, conf) in enumerate(rows):
        scores[k, index] = conf
    return boxes, scores


def test_detect_keeps_confident_boxes_only():
    found = detect(*_boxes((0.1, 0, 0.9), (0.3, 1, 0.39), (0.5, 2, 0.41)), conf=0.4, nms=0.6)
    assert sorted(arrow[5] for arrow in found) == [0, 2]


def test_detect_drops_the_weaker_of_two_overlapping_boxes_of_one_class():
    found = detect(*_boxes((0.10, 3, 0.9), (0.11, 3, 0.8), (0.50, 3, 0.7)), conf=0.4, nms=0.6)
    assert [round(arrow[0], 2) for arrow in sorted(found)] == [0.10, 0.50]


def test_detect_keeps_overlapping_boxes_of_different_classes():
    found = detect(*_boxes((0.10, 0, 0.9), (0.11, 1, 0.8)), conf=0.4, nms=0.6)
    assert len(found) == 2


def test_detect_with_nothing_confident_finds_nothing():
    assert detect(*_boxes((0.1, 0, 0.2)), conf=0.4, nms=0.6) == []


def test_detect_with_a_nan_threshold_finds_nothing_as_legacy_did():
    assert detect(*_boxes((0.1, 0, 0.9)), conf=float("nan"), nms=0.6) == []


def test_detect_gives_plain_numbers():
    found = detect(*_boxes((0.1, 2, 0.9)), conf=0.4, nms=0.6)
    assert all(type(value) is float for value in found[0][:5])
    assert found[0][5] == 2


def test_arrows_are_read_from_left_to_right():
    arrows = _boxes((0.7, 3, 0.9), (0.1, 2, 0.9), (0.5, 0, 0.9), (0.3, 1, 0.9))
    found = detect(*arrows, conf=0.4, nms=0.6)
    assert left_to_right(found) == [2, 1, 0, 3]


def test_two_arrows_with_the_same_left_edge_count_once_as_in_the_service():
    found = [(0.2, 0.1, 0.3, 0.2, 0.9, 0), (0.2, 0.5, 0.3, 0.6, 0.8, 1)]
    assert left_to_right(found) == [1]


# --- the picture that goes in -----------------------------------------------------------------


def test_the_crop_goes_in_stretched_in_capture_colour_order_from_0_to_1():
    crop = np.zeros(CROP_SHAPE, np.uint8)
    crop[..., 0], crop[..., 1], crop[..., 2] = 255, 128, 0  # B, G, R as the capture gives them
    net = _Net()
    heads = forward(net, _settings(), crop)
    assert net.blob.shape == (1, 3, 416, 416)
    assert net.blob.dtype == np.float32
    assert net.blob[0, 0].min() == pytest.approx(1.0)  # channel 0 is still B
    assert net.blob[0, 1].mean() == pytest.approx(128 / 255, abs=1e-3)
    assert net.blob[0, 2].max() == 0.0
    assert heads[0].shape == (3 * FIELDS, 13, 13)


@pytest.mark.parametrize(
    "picture",
    [
        None,
        np.zeros((0, 0, 3), np.uint8),
        np.zeros((228, 576), np.uint8),
        np.zeros((228, 576, 4), np.uint8),
    ],
    ids=["none", "empty", "gray", "four_channels"],
)
def test_a_picture_that_is_not_a_colour_crop_reads_as_nothing(picture):
    net = _Net([(0, 6, 6, 1)])
    model = RuneNetwork(net, _settings())
    assert is_colour_picture(picture) is False
    assert model.read(picture) == []
    assert model.inspect(picture) is None
    assert net.forwards == 0


def test_a_read_gives_the_classes_from_left_to_right_and_inspect_gives_the_numbers():
    model = RuneNetwork(_Net([(1, 6, 9, 3), (1, 6, 2, 0), (1, 6, 5, 2)]), _settings())
    crop = np.zeros(CROP_SHAPE, np.uint8)
    assert model.read(crop) == ["up", "left", "right"]
    detections = model.inspect(crop)
    assert detections is not None
    assert detections.directions == ("up", "left", "right")
    assert len(detections.found) == 3
    assert detections.boxes.shape[0] == detections.scores.shape[0] == 3 * 13 * 13


def test_a_tiny_crop_and_a_crop_with_nan_are_read_without_error():
    model = RuneNetwork(_Net(), _settings())
    assert model.read(np.zeros((2, 2, 3), np.uint8)) == []
    assert model.read(np.full((20, 40, 3), np.nan, np.float32)) == []


def test_opencv_errors_while_reading_are_not_caught_here():
    class Broken(_Net):
        def forward(self, names):
            raise cv2.error("forward failed")

    with pytest.raises(cv2.error):
        RuneNetwork(Broken(), _settings()).read(np.zeros(CROP_SHAPE, np.uint8))


# --- the settings file ------------------------------------------------------------------------


def _write_settings(folder: Path, meta) -> Path:
    path = folder / "rune.json"
    path.write_text(json.dumps(meta), encoding="utf-8")
    return path


def test_the_settings_are_read_as_written(tmp_path):
    settings = read_settings(_write_settings(tmp_path, META))
    assert settings.model == "net.onnx"
    assert settings.input_px == 416
    assert list(settings.classes) == META["classes"]
    assert settings.conf == 0.4


@pytest.mark.parametrize(
    ("meta", "words"),
    [
        (None, "rune.json is missing"),
        ({key: value for key, value in META.items() if key != "anchors"}, "rune.json lacks anchors"),
        (dict(META, masks=[[0], [1]]), "differ in length"),
        (dict(META, outputs=[], masks=[], scale_xy=[]), "is empty"),
        (dict(META, input=0), "is empty"),
        (dict(META, masks=None), "has no len()"),
        (["not", "a", "dict"], "rune.json lacks model"),
        (dict(META, input="416"), "not supported"),
    ],
    ids=["missing", "lacks_key", "lengths", "empty_outputs", "zero_input", "masks_none", "a_list", "input_text"],
)
def test_wrong_settings_are_a_settings_fault_with_the_legacy_words(tmp_path, meta, words):
    path = tmp_path / "rune.json" if meta is None else _write_settings(tmp_path, meta)
    with pytest.raises(ModelError) as raised:
        read_settings(path)
    assert raised.value.fault is ModelFault.SETTINGS
    assert words in str(raised.value)


def test_settings_that_are_not_json_are_a_settings_fault(tmp_path):
    path = tmp_path / "rune.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ModelError) as raised:
        read_settings(path)
    assert raised.value.fault is ModelFault.SETTINGS
    assert "Expecting property name" in str(raised.value)


# --- loading through the manifest -------------------------------------------------------------


def _model_folder(tmp_path: Path, model_bytes: bytes = b"x", meta=META, *, listed_bytes: bytes | None = None) -> Path:
    """A manifest listing net.onnx (with the hash of LISTED_BYTES, default the file's own) and rune.json."""
    listed = model_bytes if listed_bytes is None else listed_bytes
    (tmp_path / "net.onnx").write_bytes(model_bytes)
    _write_settings(tmp_path, meta)
    manifest = tmp_path / "models.toml"
    manifest.write_text(
        "schema_version = 1\n\n[[model]]\n"
        'id = "rune"\nfile = "net.onnx"\nsettings = "rune.json"\n'
        f'size_bytes = {len(listed)}\nsha256 = "{hashlib.sha256(listed).hexdigest()}"\n'
        'research_commit = "unknown"\nadded_in = "test"\n',
        encoding="utf-8",
    )
    return manifest


def test_a_network_that_fits_loads(tmp_path):
    net = _Net()
    model = load_rune_network(_model_folder(tmp_path), read_net=lambda path: net)
    assert isinstance(model, RuneNetwork)
    assert net.forwards == 1  # the self-test
    assert model.read(np.zeros(CROP_SHAPE, np.uint8)) == []


def test_opencv_is_the_default_reader(tmp_path, monkeypatch):
    read = []
    monkeypatch.setattr(cv2.dnn, "readNetFromONNX", lambda path: read.append(path) or _Net())
    load_rune_network(_model_folder(tmp_path))
    assert read == [str(tmp_path / "net.onnx")]


def test_a_network_with_the_wrong_outputs_is_unreadable(tmp_path):
    class Wrong(_Net):
        def forward(self, names):
            return [np.zeros((1, 5, 13, 13), np.float32) for _name in names]

    with pytest.raises(ModelError) as raised:
        load_rune_network(_model_folder(tmp_path), read_net=lambda path: Wrong())
    assert raised.value.fault is ModelFault.UNREADABLE
    assert "does not fit" in str(raised.value)


def test_a_file_opencv_cannot_read_is_unreadable(tmp_path):
    manifest = _model_folder(tmp_path, b"not an onnx file" * 100)
    with pytest.raises(ModelError) as raised:
        load_rune_network(manifest)
    assert raised.value.fault is ModelFault.UNREADABLE
    assert str(raised.value)


def test_settings_that_name_another_file_than_the_manifest_are_a_settings_fault(tmp_path):
    manifest = _model_folder(tmp_path, meta=dict(META, model="other.onnx"))
    with pytest.raises(ModelError) as raised:
        load_rune_network(manifest, read_net=lambda path: _Net())
    assert raised.value.fault is ModelFault.SETTINGS
    assert "other.onnx" in str(raised.value)


def test_a_model_without_a_settings_file_in_the_manifest_is_a_settings_fault(tmp_path):
    manifest = _model_folder(tmp_path)
    manifest.write_text(manifest.read_text(encoding="utf-8").replace('settings = "rune.json"\n', ""), encoding="utf-8")
    with pytest.raises(ModelError) as raised:
        load_rune_network(manifest, read_net=lambda path: _Net())
    assert raised.value.fault is ModelFault.SETTINGS


@pytest.mark.parametrize(
    ("model_bytes", "listed_bytes", "fault"),
    [
        (b"version https://git-lfs.github.com/spec/v1\noid sha256:0123\nsize 99\n", None, ModelFault.LFS_POINTER),
        (b"xx", b"x", ModelFault.WRONG_FILE),
        (b"y", b"x", ModelFault.WRONG_FILE),
    ],
    ids=["lfs_pointer", "wrong_size", "wrong_hash"],
)
def test_the_file_is_checked_against_the_manifest_before_opencv_sees_it(tmp_path, model_bytes, listed_bytes, fault):
    read = []
    manifest = _model_folder(tmp_path, model_bytes, listed_bytes=listed_bytes)
    with pytest.raises(ModelError) as raised:
        load_rune_network(manifest, read_net=lambda path: read.append(path) or _Net())
    assert raised.value.fault is fault
    assert read == []


def test_a_missing_model_file_is_missing_in_the_legacy_words(tmp_path):
    manifest = _model_folder(tmp_path)
    (tmp_path / "net.onnx").unlink()
    with pytest.raises(ModelError) as raised:
        load_rune_network(manifest, read_net=lambda path: _Net())
    assert raised.value.fault is ModelFault.MISSING
    assert str(raised.value) == "model file net.onnx is missing"


def test_the_rune_model_id_is_the_default(tmp_path):
    assert network.RUNE_MODEL_ID == "rune"
    manifest = _model_folder(tmp_path)
    with pytest.raises(ModelError) as raised:
        load_rune_network(manifest, "captcha", read_net=lambda path: _Net())
    assert raised.value.fault is ModelFault.MANIFEST


def test_a_box_that_overlaps_exactly_at_the_limit_is_kept():
    boxes = np.array([[0.0, 0.0, 1.0, 1.0], [0.0, 0.0, 0.5, 1.0]], np.float32)  # IoU exactly 0.5
    scores = np.array([[0.9, 0, 0, 0], [0.8, 0, 0, 0]], np.float32)
    assert len(detect(boxes, scores, conf=0.4, nms=0.5)) == 2
    assert len(detect(boxes, scores, conf=0.4, nms=0.49)) == 1


def test_decode_divides_rows_and_columns_each_by_their_own_count():
    head = np.full((3 * FIELDS, 10, 13), OFF, np.float32)  # 10 rows, 13 columns
    head[FIELDS : FIELDS + 4, 4, 7] = 0.0  # anchor 1, centred in its cell
    head[FIELDS + 4, 4, 7] = ON
    head[FIELDS + 5, 4, 7] = ON
    boxes, scores = decode([head], _settings())
    x1, y1, x2, y2 = boxes[int(scores.max(axis=1).argmax())]
    assert (x1 + x2) / 2 == pytest.approx((7 + 0.5) / 13, abs=1e-5)
    assert (y1 + y2) / 2 == pytest.approx((4 + 0.5) / 10, abs=1e-5)
