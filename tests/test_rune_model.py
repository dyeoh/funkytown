"""The rune network inside the bot: decoding, the file checks, and which solver answers.

The network is the rune service's YOLO, exported without its box decoding
(OpenCV computes that part wrong); the decoding is the bot's own numpy code
and has to give what PyTorch gives. tests/fixtures/rune holds crops the
service saved, with PyTorch's answers.
"""

import importlib
import json
import threading
from pathlib import Path

import cv2
import numpy as np
import pytest
from src.detection import rune_model

rs = importlib.import_module('src.modules.rune_solver')

FIXTURES = Path(__file__).parent / 'fixtures' / 'rune'
META = {
    'model': 'net.onnx', 'input': 416, 'classes': ['up', 'down', 'left', 'right'],
    'anchors': [[10, 13], [16, 30], [33, 23], [30, 61], [62, 45],
                [59, 119], [116, 90], [156, 198], [373, 326]],
    'masks': [[6, 7, 8]], 'scale_xy': [1.05], 'outputs': ['head32'], 'conf': 0.4, 'nms': 0.6,
}
FIELDS = 5 + len(META['classes'])
OFF, ON = -20.0, 20.0


def _head(cells, grid=13):
    """One raw output with nothing in it but CELLS: [(anchor, row, col, class index)], each a sure arrow."""
    head = np.full((3 * FIELDS, grid, grid), OFF, np.float32)
    for anchor, row, col, index in cells:
        base = anchor * FIELDS
        head[base:base + 4, row, col] = 0.0          # centred in its cell, the anchor's own size
        head[base + 4, row, col] = ON
        head[base + 5 + index, row, col] = ON
    return head


# --------------------------------------------------------------------------
# decode
# --------------------------------------------------------------------------

def test_decode_places_a_box_by_its_cell_and_anchor():
    boxes, scores = rune_model.decode([_head([(1, 5, 7, 2)])], META)
    best = int(scores.max(axis=1).argmax())
    x1, y1, x2, y2 = boxes[best]
    assert scores[best].argmax() == 2 and scores[best, 2] > 0.99
    assert (x1 + x2) / 2 == pytest.approx(7.5 / 13, abs=1e-5)
    assert (y1 + y2) / 2 == pytest.approx(5.5 / 13, abs=1e-5)
    assert x2 - x1 == pytest.approx(156 / 416, abs=1e-5)      # anchor 7 of the mask [6, 7, 8]
    assert y2 - y1 == pytest.approx(198 / 416, abs=1e-5)


def test_decode_stretches_the_centre_by_scale_xy():
    head = _head([(0, 2, 3, 0)])
    head[0:2, 2, 3] = 1.0                              # off the cell's middle: scale_xy now matters
    boxes, scores = rune_model.decode([head], META)
    x1, y1, x2, y2 = boxes[int(scores.max(axis=1).argmax())]
    scale = META['scale_xy'][0]
    offset = 1 / (1 + np.exp(-1.0)) * scale - 0.5 * (scale - 1)
    assert (x1 + x2) / 2 == pytest.approx((3 + offset) / 13, abs=1e-5)
    assert (y1 + y2) / 2 == pytest.approx((2 + offset) / 13, abs=1e-5)
    assert offset != pytest.approx(1 / (1 + np.exp(-1.0)), abs=1e-3)


def test_decode_gives_every_anchor_of_every_cell_a_row():
    heads = [_head([], grid=52), _head([], grid=26), _head([])]
    meta = dict(META, masks=[[0, 1, 2], [3, 4, 5], [6, 7, 8]], scale_xy=[1.2, 1.1, 1.05])
    boxes, scores = rune_model.decode(heads, meta)
    assert boxes.shape == (3 * (52 * 52 + 26 * 26 + 13 * 13), 4)
    assert scores.shape == (len(boxes), 4)
    assert scores.max() < 1e-6


def test_decode_survives_extreme_outputs():
    head = _head([(0, 0, 0, 0)])
    head[2:4, 0, 0] = 1e6                              # a width and height that would overflow exp()
    boxes, scores = rune_model.decode([head], META)
    assert np.isfinite(boxes).all() and np.isfinite(scores).all()


# --------------------------------------------------------------------------
# detect and order
# --------------------------------------------------------------------------

def _boxes(*rows):
    """(boxes, scores) from rows of (x1, class index, confidence); every box is 0.1 wide and high."""
    boxes = np.array([[x, 0.4, x + 0.1, 0.5] for x, _index, _conf in rows], np.float32)
    scores = np.zeros((len(rows), 4), np.float32)
    for k, (_x, index, conf) in enumerate(rows):
        scores[k, index] = conf
    return boxes, scores


def test_detect_keeps_confident_boxes_only():
    found = rune_model.detect(*_boxes((0.1, 0, 0.9), (0.3, 1, 0.39), (0.5, 2, 0.41)), conf=0.4, nms=0.6)
    assert sorted(arrow[5] for arrow in found) == [0, 2]


def test_detect_drops_the_weaker_of_two_overlapping_boxes_of_one_class():
    found = rune_model.detect(*_boxes((0.10, 3, 0.9), (0.11, 3, 0.8), (0.50, 3, 0.7)), conf=0.4, nms=0.6)
    assert [round(arrow[0], 2) for arrow in sorted(found)] == [0.10, 0.50]


def test_detect_keeps_overlapping_boxes_of_different_classes():
    found = rune_model.detect(*_boxes((0.10, 0, 0.9), (0.11, 1, 0.8)), conf=0.4, nms=0.6)
    assert len(found) == 2


def test_detect_with_nothing_confident_finds_nothing():
    assert rune_model.detect(*_boxes((0.1, 0, 0.2)), conf=0.4, nms=0.6) == []


def test_arrows_are_read_from_left_to_right():
    arrows = _boxes((0.7, 3, 0.9), (0.1, 2, 0.9), (0.5, 0, 0.9), (0.3, 1, 0.9))
    found = rune_model.detect(*arrows, conf=0.4, nms=0.6)
    assert rune_model.left_to_right(found) == [2, 1, 0, 3]


def test_two_arrows_with_the_same_left_edge_count_once_as_in_the_service():
    found = [(0.2, 0.1, 0.3, 0.2, 0.9, 0), (0.2, 0.5, 0.3, 0.6, 0.8, 1)]
    assert rune_model.left_to_right(found) == [1]


# --------------------------------------------------------------------------
# the picture that goes in
# --------------------------------------------------------------------------

class _Net:
    def __init__(self):
        self.blob = None

    def setInput(self, blob):
        self.blob = blob

    def forward(self, names):
        return [_head([])[None] for _name in names]


def test_the_crop_goes_in_stretched_in_capture_colour_order_from_0_to_1():
    crop = np.zeros((228, 576, 3), np.uint8)
    crop[..., 0], crop[..., 1], crop[..., 2] = 255, 128, 0       # B, G, R as the capture gives them
    net = _Net()
    heads = rune_model.forward(net, META, crop)
    assert net.blob.shape == (1, 3, 416, 416) and net.blob.dtype == np.float32
    assert net.blob[0, 0].min() == pytest.approx(1.0)            # channel 0 is still B
    assert net.blob[0, 1].mean() == pytest.approx(128 / 255, abs=1e-3)
    assert net.blob[0, 2].max() == 0.0
    assert heads[0].shape == (3 * FIELDS, 13, 13)


# --------------------------------------------------------------------------
# the model file
# --------------------------------------------------------------------------

def _model_dir(tmp_path, model_bytes=None, meta=META):
    if meta is not None:
        (tmp_path / rune_model.META_FILE).write_text(json.dumps(meta), encoding='utf-8')
    if model_bytes is not None:
        (tmp_path / META['model']).write_bytes(model_bytes)
    return str(tmp_path)


def test_a_git_lfs_pointer_is_no_model(tmp_path, capsys):
    pointer = b'version https://git-lfs.github.com/spec/v1\noid sha256:0123\nsize 255764701\n'
    model = rune_model.RuneModel(_model_dir(tmp_path, pointer))
    assert model.available is False
    assert 'Git LFS pointer' in model.problem
    assert model.read(np.zeros((228, 576, 3), np.uint8)) == []
    assert 'Local model not usable' in capsys.readouterr().out


def test_a_missing_model_file_is_no_model(tmp_path):
    model = rune_model.RuneModel(_model_dir(tmp_path))
    assert model.available is False and 'is missing' in model.problem


def test_missing_settings_are_no_model(tmp_path):
    model = rune_model.RuneModel(_model_dir(tmp_path, meta=None))
    assert model.available is False and rune_model.META_FILE in model.problem


def test_incomplete_settings_are_no_model(tmp_path):
    meta = {key: value for key, value in META.items() if key != 'anchors'}
    model = rune_model.RuneModel(_model_dir(tmp_path, b'x', meta))
    assert model.available is False and 'anchors' in model.problem


def test_a_file_that_is_not_a_network_is_no_model(tmp_path):
    model = rune_model.RuneModel(_model_dir(tmp_path, b'not an onnx file' * 100))
    assert model.available is False and model.problem


def test_a_network_with_the_wrong_outputs_is_no_model(tmp_path, monkeypatch):
    class Wrong(_Net):
        def forward(self, names):
            return [np.zeros((1, 5, 13, 13), np.float32) for _name in names]
    monkeypatch.setattr(rune_model, 'load_net', lambda path: Wrong())
    model = rune_model.RuneModel(_model_dir(tmp_path, b'x'))
    assert model.available is False and 'does not fit' in model.problem


def test_settings_of_the_wrong_kind_are_no_model(tmp_path):
    empty = dict(META, outputs=[], masks=[], scale_xy=[])
    for wrong in (dict(META, masks=None), empty, ['not', 'a', 'dict']):
        model = rune_model.RuneModel(_model_dir(tmp_path, b'x', wrong))
        assert model.available is False and model.problem


@pytest.mark.parametrize('picture', [
    None,
    np.zeros((0, 0, 3), np.uint8),
    np.zeros((228, 576), np.uint8),
    np.zeros((228, 576, 4), np.uint8),
])
def test_a_picture_that_is_not_a_colour_crop_reads_as_nothing(tmp_path, monkeypatch, picture):
    monkeypatch.setattr(rune_model, 'load_net', lambda path: _Net())
    model = rune_model.RuneModel(_model_dir(tmp_path, b'x'))
    assert model.available is True
    assert model.read(picture) == []


def test_a_network_that_fits_is_a_model(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rune_model, 'load_net', lambda path: _Net())
    model = rune_model.RuneModel(_model_dir(tmp_path, b'x'))
    assert model.available is True and model.problem == ''
    assert model.read(np.zeros((228, 576, 3), np.uint8)) == []
    assert 'Local model ready' in capsys.readouterr().out


# --------------------------------------------------------------------------
# the real network on crops the service saved
# --------------------------------------------------------------------------

def _real_model():
    try:
        meta = rune_model.load_meta(rune_model.MODEL_DIR)
        rune_model.load_net(str(Path(rune_model.MODEL_DIR) / meta['model']))
    except rune_model.RuneModelError as error:
        pytest.skip(f'no rune model in this checkout: {error}')
    return rune_model.RuneModel()


def test_the_real_network_reads_saved_crops_as_pytorch_does():
    model = _real_model()
    answers = json.loads((FIXTURES / 'answers.json').read_text(encoding='utf-8'))
    assert len(answers) >= 6
    letters = {'u': 'up', 'd': 'down', 'l': 'left', 'r': 'right'}
    for name, answer in answers.items():
        crop = cv2.imread(str(FIXTURES / name))
        assert crop is not None, name
        assert model.read(crop) == [letters[c] for c in answer], name


# --------------------------------------------------------------------------
# which solver answers
# --------------------------------------------------------------------------

class _Model:
    def __init__(self, available=True, arrows=('up', 'down', 'left', 'right')):
        self.available = available
        self.problem = '' if available else 'model file is missing'
        self.arrows = list(arrows)
        self.reads = 0

    def read(self, crop):
        self.reads += 1
        return self.arrows


def _solver(monkeypatch, mode, model, api):
    calls = []
    monkeypatch.setattr(rs, '_get_solver_mode', lambda: mode)
    monkeypatch.setattr(rs, 'local_model', lambda: model)
    monkeypatch.setattr(rs, '_capture_rune_region', lambda: np.zeros((228, 576, 3), np.uint8))
    monkeypatch.setattr(rs, '_solve_api', lambda: calls.append('api') or list(api))
    return calls


def test_local_mode_reads_with_the_model(monkeypatch):
    model = _Model()
    calls = _solver(monkeypatch, 'local', model, api=['left'] * 4)
    assert rs.solve_rune() == ['up', 'down', 'left', 'right']
    assert calls == [] and model.reads == 1


def test_local_mode_keeps_a_short_reading_and_does_not_ask_the_api(monkeypatch):
    calls = _solver(monkeypatch, 'local', _Model(arrows=('up', 'down')), api=['left'] * 4)
    assert rs.solve_rune() == ['up', 'down']
    assert calls == []


def test_local_mode_without_a_model_uses_the_api(monkeypatch, capsys):
    calls = _solver(monkeypatch, 'local', _Model(available=False), api=['left'] * 4)
    assert rs.solve_rune() == ['left'] * 4
    assert calls == ['api']
    assert 'No local model (model file is missing), using the API' in capsys.readouterr().out


def test_api_mode_takes_the_services_answer(monkeypatch):
    model = _Model()
    calls = _solver(monkeypatch, 'api', model, api=['left'] * 4)
    assert rs.solve_rune() == ['left'] * 4
    assert calls == ['api'] and model.reads == 0


def test_api_mode_falls_back_to_the_model(monkeypatch):
    model = _Model()
    calls = _solver(monkeypatch, 'api', model, api=[])
    assert rs.solve_rune() == ['up', 'down', 'left', 'right']
    assert calls == ['api'] and model.reads == 1


def test_api_mode_falls_back_when_the_service_finds_too_few(monkeypatch):
    model = _Model()
    _solver(monkeypatch, 'api', model, api=['left', 'up'])
    assert rs.solve_rune() == ['up', 'down', 'left', 'right']
    assert model.reads == 1


def test_api_mode_keeps_the_services_few_arrows_when_the_model_finds_none(monkeypatch):
    _solver(monkeypatch, 'api', _Model(arrows=()), api=['left', 'up'])
    assert rs.solve_rune() == ['left', 'up']


def test_api_mode_keeps_the_services_few_arrows_without_a_model(monkeypatch):
    _solver(monkeypatch, 'api', _Model(available=False), api=['left', 'up'])
    assert rs.solve_rune() == ['left', 'up']


def test_api_mode_with_no_service_and_no_model_gives_nothing(monkeypatch):
    calls = _solver(monkeypatch, 'api', _Model(available=False), api=[])
    assert rs.solve_rune() == []
    assert calls == ['api']


def test_no_frame_gives_nothing(monkeypatch):
    model = _Model()
    _solver(monkeypatch, 'local', model, api=[])
    monkeypatch.setattr(rs, '_capture_rune_region', lambda: None)
    assert rs.solve_rune() == []
    assert model.reads == 0


def test_a_model_that_fails_while_reading_gives_nothing(monkeypatch, capsys):
    class Broken(_Model):
        def read(self, crop):
            raise cv2.error('forward failed')
    _solver(monkeypatch, 'local', Broken(), api=[])
    assert rs.solve_rune() == []
    assert 'Local model failed' in capsys.readouterr().out


def test_the_model_is_loaded_once_and_preload_does_it_in_the_background(monkeypatch):
    made = []
    monkeypatch.setattr(rs, '_model', None)
    monkeypatch.setattr(rs, 'RuneModel', lambda: made.append(1) or _Model())
    thread = rs.preload()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert rs.local_model() is rs.local_model()
    assert made == [1]


def test_two_callers_at_once_get_the_one_model(monkeypatch):
    made, release, got = [], threading.Event(), []

    def slow_model():
        made.append(1)
        release.wait(timeout=5)
        return _Model()
    monkeypatch.setattr(rs, '_model', None)
    monkeypatch.setattr(rs, 'RuneModel', slow_model)
    callers = [threading.Thread(target=lambda: got.append(rs.local_model())) for _ in range(2)]
    for caller in callers:
        caller.start()
    release.set()
    for caller in callers:
        caller.join(timeout=5)
    assert made == [1]
    assert len(got) == 2 and got[0] is got[1]
