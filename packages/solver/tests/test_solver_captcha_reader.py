"""The captcha reader: its files and their checks, the networks' input, and a read (stand-in networks only)."""

from __future__ import annotations

import hashlib
import json
import threading

import cv2
import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_solver.captcha import reader as reader_module
from maple_solver.captcha.answer import NO_READING
from maple_solver.captcha.names import NameList
from maple_solver.captcha.reader import (
    MODEL_H,
    MODEL_W,
    READ_FRAMES,
    CaptchaNetwork,
    CaptchaReader,
    NetworkClassesError,
    ReaderSettings,
    crop_strip,
    load_captcha_reader,
    network_entry_id,
    read_reader_settings,
    strip_blob,
)
from maple_solver.manifest import LFS_POINTER_HEAD, ModelError, ModelFault, read_manifest
from structlog.testing import capture_logs

CHARSET = "abcdefghijklmnopqrstuvwxyzABDEFGHIJKLMNPQRTY"
CLASSES = len(CHARSET) + 1
META = {"charset": CHARSET, "top_share": 0.25, "models": ["a", "b", "c"]}
COLUMNS = 48
FEATURES = 4
NAMES = NameList(["FurPuff", "PacPinky"])


def _logits(text, columns=COLUMNS, classes=CLASSES, sure=8.0):
    """1 x classes x 1 x W head output: the blank everywhere but one sure letter of TEXT every few columns."""
    out = np.zeros((1, classes, 1, columns), np.float32)
    out[0, 0, 0, :] = sure
    step = columns // (len(text) + 1)
    for i, ch in enumerate(text):
        out[0, 0, 0, step * (i + 1)] = 0.0
        out[0, 1 + CHARSET.index(ch), 0, step * (i + 1)] = sure
    return out


class _Frames:
    """The frames part: T x FEATURES x 1 x W features, the frame's mean in every cell; remembers its input."""

    def __init__(self, log):
        self.log = log
        self.blob = None

    def setInput(self, blob):
        self.blob = blob

    def forward(self):
        self.log.append("frames")
        frames = self.blob.shape[0]
        means = self.blob.reshape(frames, -1).mean(axis=1)
        return np.broadcast_to(means[:, None, None, None], (frames, FEATURES, 1, COLUMNS)).astype(np.float32)


class _Head:
    """The head part: fixed logits for TEXT; remembers the fused input it got."""

    def __init__(self, log, text="FurvPu", classes=CLASSES):
        self.log = log
        self.text = text
        self.classes = classes
        self.fused = None

    def setInput(self, blob):
        self.fused = blob

    def forward(self):
        self.log.append("head")
        return _logits(self.text, classes=self.classes)


def _network(text="FurvPu", log=None):
    log = [] if log is None else log
    return CaptchaNetwork(_Frames(log), _Head(log, text), META["top_share"])


def _settings(**changes):
    meta = dict(META, **changes)
    return ReaderSettings(meta["charset"], meta["top_share"], tuple(meta["models"]))


def _strips(frames=READ_FRAMES, value=100):
    return [np.full((MODEL_H, MODEL_W, 3), value, np.uint8) for _ in range(frames)]


# --- the input -----------------------------------------------------------------------------------


def test_the_blob_is_bgr_scaled_to_one_frame_by_frame():
    strips = [np.full((MODEL_H, MODEL_W, 3), (0, 128, 255), np.uint8), np.zeros((MODEL_H, MODEL_W, 3), np.uint8)]
    blob = strip_blob(strips)
    assert blob.shape == (2, 3, MODEL_H, MODEL_W)
    assert blob.dtype == np.float32
    assert np.allclose(blob[0, :, 0, 0], [0.0, 128 / 255, 1.0])  # BGR kept, not swapped
    assert blob[1].max() == 0.0


def test_a_strip_of_another_size_is_resized_to_the_networks_input():
    blob = strip_blob([np.full((44, 200, 3), 51, np.uint8)])
    assert blob.shape == (1, 3, MODEL_H, MODEL_W)
    assert np.allclose(blob, 0.2)


def test_crop_strip_cuts_the_box_and_resizes_it():
    frame = np.zeros((300, 400, 3), np.uint8)
    frame[100:144, 50:246] = 200
    strip = crop_strip(frame, (50, 100, 196, 44))
    assert strip.shape == (MODEL_H, MODEL_W, 3)
    assert strip.dtype == np.uint8
    assert strip.min() == 200


def test_a_network_fuses_the_frames_before_its_head():
    log = []
    network = _network(log=log)
    blob = strip_blob(_strips(8))
    log_probs = network.log_probs(blob)
    assert log == ["frames", "head"]
    assert network._head.fused.shape == (1, 2 * FEATURES, 1, COLUMNS)
    assert np.allclose(np.exp(log_probs).sum(axis=1), 1.0)
    assert log_probs.shape == (COLUMNS, len(CHARSET) + 1)


# --- a read --------------------------------------------------------------------------------------


def test_a_read_votes_and_weighs_the_names_only_when_given():
    reader = CaptchaReader([_network("FurvPu"), _network("FurPu"), _network("FurvPu")], _settings())
    without = reader.read(_strips())
    assert without.answer == "FurvPu"
    assert without.texts == ("FurvPu", "FurPu", "FurvPu")
    assert np.isclose(without.agreement, 2 / 3)
    assert without.listed == ""
    with_names = reader.read(_strips(), names=NAMES)
    assert with_names.listed == "FurPu"
    assert with_names.names_timed_out is False
    assert reader.charset == CHARSET


def test_no_strips_is_no_reading_and_runs_no_network():
    log = []
    reader = CaptchaReader([_network(log=log)], _settings())
    assert reader.read([]) == NO_READING
    assert reader.read(np.zeros((0, MODEL_H, MODEL_W, 3), np.uint8), names=NAMES) == NO_READING
    assert log == []


def test_a_read_is_logged_with_its_answers_and_time():
    clock = FakeClock()
    reader = CaptchaReader([_network("FurvPu")], _settings(), clock=clock)
    with capture_logs() as logs:
        reader.read(_strips(16), names=NAMES)
    assert len(logs) == 1
    entry = logs[0]
    assert entry["event"] == "solver.captcha_read"
    assert entry["log_level"] == "info"
    assert entry["frame_count"] == 16
    assert entry["answer"] == "FurvPu"
    assert entry["listed"] == "FurPu"
    assert entry["read_ms"] == 0.0


def test_a_name_search_past_its_time_is_marked():
    class Jumping(FakeClock):
        def now(self):
            self.advance(5.0)
            return super().now()

    reader = CaptchaReader([_network("FurvPu")], _settings(), clock=Jumping(), name_search_s=3.0)
    reading = reader.read(_strips(4), names=NAMES)
    assert reading.listed == "FurvPu"
    assert reading.names_timed_out is True


def test_two_threads_never_run_the_networks_at_once():
    inside, overlaps = [], []

    class Slow(_Frames):
        def forward(self):
            inside.append(1)
            if len(inside) > 1:
                overlaps.append(1)
            threading.Event().wait(0.02)
            inside.pop()
            return super().forward()

    log = []
    reader = CaptchaReader([CaptchaNetwork(Slow(log), _Head(log), 0.25)], _settings())
    threads = [threading.Thread(target=reader.read, args=(_strips(2),)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert log.count("frames") == 4
    assert overlaps == []


# --- the files -----------------------------------------------------------------------------------


def _folder(tmp_path, *, meta=META, files=None, listed=None, settings="reader.json", ids=None):
    """reader.json, six small network files and a manifest of them (LISTED's bytes, default the files')."""
    if meta is not None:
        text = meta if isinstance(meta, str) else json.dumps(meta)
        (tmp_path / "reader.json").write_text(text, encoding="utf-8")
    files = {f"{n}_{p}": f"{n}{p}".encode() for n in "abc" for p in ("frames", "head")} if files is None else files
    lines = ["schema_version = 1", ""]
    for stem, data in files.items():
        if data is not None:
            (tmp_path / f"{stem}.onnx").write_bytes(data)
        listed_bytes = (listed or {}).get(stem, data or b"")
        entry_settings = settings if not isinstance(settings, dict) else settings.get(stem, "reader.json")
        lines += [
            "[[model]]",
            f'id = "{(ids or {}).get(stem, "captcha_" + stem)}"',
            f'file = "{stem}.onnx"',
            *([f'settings = "{entry_settings}"'] if entry_settings else []),
            f"size_bytes = {len(listed_bytes)}",
            f'sha256 = "{hashlib.sha256(listed_bytes).hexdigest()}"',
            'research_commit = "unknown"',
            'added_in = "test"',
            "",
        ]
    manifest = tmp_path / "models.toml"
    manifest.write_text("\n".join(lines), encoding="utf-8")
    return manifest


class _Opened:
    """Stands in for OpenCV's ONNX reader: a frames or a head part by the file's name; counts what it opened."""

    def __init__(self, classes=CLASSES, error_on=None):
        self.paths = []
        self.log = []
        self.classes = classes
        self.error_on = error_on

    def __call__(self, path):
        self.paths.append(path)
        if self.error_on and path.endswith(self.error_on):
            raise cv2.error("cannot parse")
        if path.endswith("_frames.onnx"):
            return _Frames(self.log)
        return _Head(self.log, classes=self.classes)


def test_the_reader_loads_every_network_in_the_settings_order(tmp_path):
    opened = _Opened()
    reader = load_captcha_reader(_folder(tmp_path), read_net=opened)
    assert isinstance(reader, CaptchaReader)
    assert [path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for path in opened.paths] == [
        "a_frames.onnx",
        "a_head.onnx",
        "b_frames.onnx",
        "b_head.onnx",
        "c_frames.onnx",
        "c_head.onnx",
    ]
    assert opened.log == ["frames", "head"] * 6  # each network run on one frame, then on a whole reading
    assert reader.settings == _settings()
    assert reader.read(_strips(3)).texts == ("FurvPu",) * 3


def test_each_network_is_tried_on_one_frame_and_on_a_whole_reading(tmp_path, monkeypatch):
    sizes = []
    real = CaptchaNetwork.log_probs

    def spy(self, blob):
        sizes.append(blob.shape[0])
        return real(self, blob)

    monkeypatch.setattr(CaptchaNetwork, "log_probs", spy)
    load_captcha_reader(_folder(tmp_path), read_net=_Opened())
    assert sizes == [1, READ_FRAMES] * 3


def _fault(manifest, **kwargs):
    with pytest.raises(ModelError) as caught:
        load_captcha_reader(manifest, **kwargs)
    return caught.value


def test_networks_of_other_letters_are_refused_with_the_network_named(tmp_path):
    error = _fault(_folder(tmp_path, meta=dict(META, charset="abc")), read_net=_Opened())
    assert isinstance(error, NetworkClassesError)
    assert error.fault is ModelFault.UNREADABLE
    assert error.network == "a"
    assert error.classes == len(CHARSET) + 1
    assert "'a' has 45 classes, reader.json 3 letters" in str(error)


def test_a_file_opencv_cannot_read_is_unreadable_with_opencvs_error_kept(tmp_path):
    error = _fault(_folder(tmp_path), read_net=_Opened(error_on="b_head.onnx"))
    assert error.fault is ModelFault.UNREADABLE
    assert isinstance(error.__cause__, cv2.error)
    assert "cannot parse" in str(error)


def test_a_network_that_raises_on_its_first_run_is_unreadable(tmp_path):
    class Broken(_Opened):
        def __call__(self, path):
            net = super().__call__(path)
            if path.endswith("c_head.onnx"):
                net.forward = lambda: (_ for _ in ()).throw(cv2.error("bad shape"))
            return net

    error = _fault(_folder(tmp_path), read_net=Broken())
    assert error.fault is ModelFault.UNREADABLE


@pytest.mark.parametrize(
    ("change", "fault", "words"),
    [
        ({"meta": None}, ModelFault.MISSING, "reader.json is missing"),
        ({"meta": dict(META, models=[])}, ModelFault.MISSING, "reader.json names no networks"),
        ({"meta": "{not json"}, ModelFault.SETTINGS, "reader.json: "),
        ({"meta": "[1, 2]"}, ModelFault.SETTINGS, "reader.json is not a JSON object"),
        ({"meta": {"charset": "ab", "models": ["a"]}}, ModelFault.SETTINGS, "reader.json lacks top_share"),
        ({"meta": dict(META, charset=["a", "b"])}, ModelFault.SETTINGS, "charset must be text"),
        ({"meta": dict(META, top_share=True)}, ModelFault.SETTINGS, "top_share a number"),
        ({"meta": dict(META, top_share="0.25")}, ModelFault.SETTINGS, "top_share a number"),
        ({"meta": dict(META, top_share=float("nan"))}, ModelFault.SETTINGS, "top_share a number"),
        ({"meta": dict(META, top_share=float("inf"))}, ModelFault.SETTINGS, "top_share a number"),
        ({"meta": dict(META, models="abc")}, ModelFault.SETTINGS, "models must be a list of names"),
        ({"meta": dict(META, models=["a", 2])}, ModelFault.SETTINGS, "models must be a list of names"),
        ({"meta": dict(META, models=["a", "d"])}, ModelFault.MANIFEST, "lists no model 'captcha_d_frames'"),
        ({"settings": ""}, ModelFault.MANIFEST, "must name one settings file"),
        ({"settings": {"b_head": "other.json"}}, ModelFault.MANIFEST, "must name one settings file"),
        (
            {"ids": {s: "rune_" + s for s in ("a_frames", "a_head", "b_frames", "b_head", "c_frames", "c_head")}},
            ModelFault.MANIFEST,
            "lists no model 'captcha_*'",
        ),
    ],
    ids=[
        "no_reader_json",
        "no_networks",
        "not_json",
        "not_an_object",
        "lacks_a_key",
        "charset_a_list",
        "top_share_a_flag",
        "top_share_text",
        "top_share_nan",
        "top_share_infinite",
        "models_text",
        "models_not_names",
        "network_not_in_the_manifest",
        "no_settings_named",
        "two_settings_files",
        "no_captcha_entries",
    ],
)
def test_wrong_settings_and_manifests_are_refused_before_any_network_is_read(tmp_path, change, fault, words):
    opened = _Opened()
    error = _fault(_folder(tmp_path, **change), read_net=opened)
    assert error.fault is fault
    assert words in str(error)
    assert opened.paths == []


@pytest.mark.parametrize(
    ("files", "listed", "fault"),
    [
        (
            {"a_frames": b"x", "a_head": None, "b_frames": b"x", "b_head": b"x", "c_frames": b"x", "c_head": b"x"},
            None,
            ModelFault.MISSING,
        ),
        (
            {
                "a_frames": b"x",
                "a_head": b"x",
                "b_frames": b"x",
                "b_head": b"x",
                "c_frames": b"x",
                "c_head": LFS_POINTER_HEAD + b".github.com/spec/v1\n",
            },
            None,
            ModelFault.LFS_POINTER,
        ),
        (None, {"c_frames": b"cframes!"}, ModelFault.WRONG_FILE),
        (None, {"b_head": b"bhead_x"}, ModelFault.WRONG_FILE),
    ],
    ids=["a_head_missing", "lfs_pointer", "wrong_size", "wrong_sha256"],
)
def test_every_network_file_is_checked_against_the_manifest_before_any_is_read(tmp_path, files, listed, fault):
    opened = _Opened()
    error = _fault(_folder(tmp_path, files=files, listed=listed), read_net=opened)
    assert error.fault is fault
    assert opened.paths == []


def test_a_missing_manifest_is_a_manifest_fault(tmp_path):
    assert _fault(tmp_path / "models.toml").fault is ModelFault.MANIFEST


def test_read_reader_settings_keeps_the_values_as_written(tmp_path):
    path = tmp_path / "reader.json"
    path.write_text(json.dumps(dict(META, top_share=1)), encoding="utf-8")
    settings = read_reader_settings(path)
    assert settings == ReaderSettings(CHARSET, 1, ("a", "b", "c"))


def test_the_entry_ids_name_the_network_and_its_part():
    assert network_entry_id("captcha", "a", "frames") == "captcha_a_frames"


def test_the_repository_manifest_lists_the_six_files_with_one_settings_file():
    manifest = read_manifest(reader_module.Path(__file__).resolve().parents[3] / "assets" / "models.toml")
    path = reader_module.reader_settings_path(manifest, "captcha")
    settings = read_reader_settings(path)
    for name in settings.networks:
        for part in reader_module.PARTS:
            entry = manifest.entry(network_entry_id("captcha", name, part))
            assert entry.settings == path
            assert entry.file.name == f"{name}_{part}.onnx"
