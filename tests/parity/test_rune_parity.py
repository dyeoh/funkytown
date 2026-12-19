"""Parity: the legacy bot's rune solver through ``maple_solver`` against the legacy rune code.

The legacy side is ``legacy_rune_reference``, a frozen verbatim copy of
``src/detection/rune_model.py`` and ``src/modules/rune_solver.py`` at ``legacy-baseline``.
The new side is ``maple_solver.rune`` and today's ``src/modules/rune_solver.py``, the
adapter over it.

Gate (docs/port-backlog.md, R4 rune: "saved crops: the same directions"):

* the network: on every saved rune picture the repository has and on degenerate pictures,
  the same raw outputs, boxes, scores, arrows and directions. On a stand-in network
  everywhere; on the real model (Git LFS, marked ``model``) where the file is;
* the files: the same "no model" verdict and the same words for a missing or LFS-pointer
  model, a wrong ``rune.json``, a file OpenCV cannot read and a network with the wrong
  outputs. One difference is expected and asserted: a truncated model is refused by its
  size before OpenCV sees it, with other words;
* the choice: ``solve_rune()`` in both modes against a fake rune service on 127.0.0.1 (a
  good answer, fewer than four arrows, a timeout, a refused connection, a reply that is
  not JSON and others): the same directions, the same lines printed, the same requests
  and the same number of crops taken.
"""

from __future__ import annotations

import glob
import importlib
import json
import os
import re
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import structlog
from maple_core.timing import Deadline
from maple_solver.loading import ModelSlot
from maple_solver.manifest import NoModel, sha256_of
from maple_solver.rune.network import RuneNetwork, load_rune_network
from maple_solver.rune.solver import RuneSolver
from src.common import config
from src.common.local_settings import local_settings

from . import legacy_rune_reference as legacy
from .rune_cases import FIXTURES, FRAME_SHAPE, RUNE_AREA, degenerate_pictures, differences, saved_pictures

rs = importlib.import_module("src.modules.rune_solver")

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "assets" / "models.toml"
META = json.loads((ROOT / "assets" / "detection" / "rune" / "rune.json").read_text(encoding="utf-8"))
FIELDS = 5 + len(META["classes"])
OFF, ON = -20.0, 20.0
LOAD_WAIT_S = 300.0
QUICK_TIMEOUT_S = (5.0, 0.3)
SLOW_S = 3.0
LFS_POINTER = b"version https://git-lfs.github.com/spec/v1\noid sha256:0123\nsize 255764701\n"
TRUNCATED_BYTES = 1 << 20


@pytest.fixture(autouse=True)
def package_logs_off():
    """maple_solver's own log events are dropped here, so stdout holds only what legacy printed.

    The legacy bot does not configure logging, so in the bot those events print to the
    console as well, after legacy's lines; that is checked in the package's tests.
    """

    def drop(*_args):
        raise structlog.DropEvent

    saved = structlog.get_config()
    structlog.configure(processors=[drop], cache_logger_on_first_use=False)
    yield
    structlog.configure(**saved)


# --- pictures ----------------------------------------------------------------------------------


SAVED = saved_pictures()
DEGENERATE = degenerate_pictures()


# --- a stand-in network ------------------------------------------------------------------------


def _head(cells, grid):
    head = np.full((3 * FIELDS, grid, grid), OFF, np.float32)
    for anchor, row, col, index in cells:
        base = anchor * FIELDS
        head[base : base + 4, row, col] = 0.0
        head[base + 4, row, col] = ON
        head[base + 5 + index, row, col] = ON
    return head


class StandIn:
    """A network with the real model's outputs (three heads) that depend on the picture.

    Fixed sure arrows (``cells`` on the 13x13 head), plus noise moved by the picture's mean,
    so different pictures give different boxes and NaN pictures give NaN outputs.
    ``fail_reads`` makes every forward after the self-test raise ``cv2.error``.
    """

    cells: tuple = ((1, 6, 2, 2), (1, 6, 5, 0), (1, 6, 8, 3), (1, 6, 11, 1))
    fail_reads = False

    def __init__(self):
        self.blob = None
        self.forwards = 0

    def setInput(self, blob):
        self.blob = blob

    def forward(self, names):
        self.forwards += 1
        if self.fail_reads and self.forwards > 1:
            raise cv2.error("forward failed")
        shift = float(self.blob.mean())
        heads = []
        for name, grid in zip(names, (52, 26, 13), strict=True):
            noise = np.random.default_rng(len(name) * grid).normal(-5.0, 2.0, (3 * FIELDS, grid, grid))
            head = _head(self.cells if grid == 13 else (), grid)
            head = np.maximum(head, (noise + shift).astype(np.float32))
            heads.append(head[None])
        return heads


@pytest.fixture
def stand_in(monkeypatch):
    """OpenCV's ONNX reader answers with a stand-in network, on both sides."""
    made = []

    def read(path):
        made.append(StandIn())
        return made[-1]

    monkeypatch.setattr(cv2.dnn, "readNetFromONNX", read)
    monkeypatch.setattr(StandIn, "cells", StandIn.cells)
    monkeypatch.setattr(StandIn, "fail_reads", False)
    return made


def _model_folder(folder: Path, model_bytes: bytes = b"stand-in", meta=META, *, listed: bytes | None = None) -> Path:
    """rune.json, the model file and a manifest for it (listing LISTED's size and hash, default the file's)."""
    folder.mkdir(parents=True, exist_ok=True)
    if meta is not None:
        text = meta if isinstance(meta, str) else json.dumps(meta)
        (folder / "rune.json").write_text(text, encoding="utf-8")
    model = folder / META["model"]
    if model_bytes is not None:
        model.write_bytes(model_bytes)
    listed_bytes = model_bytes if listed is None else listed
    size, digest = 0, "0" * 64
    if listed_bytes is not None:
        (folder / "listed.bin").write_bytes(listed_bytes)
        size, digest = len(listed_bytes), sha256_of(folder / "listed.bin")
    manifest = folder / "models.toml"
    manifest.write_text(
        "schema_version = 1\n\n[[model]]\n"
        f'id = "rune"\nfile = "{META["model"]}"\nsettings = "rune.json"\n'
        f'size_bytes = {size}\nsha256 = "{digest}"\nresearch_commit = "unknown"\nadded_in = "test"\n',
        encoding="utf-8",
    )
    return manifest


def _new_model(manifest: Path) -> RuneNetwork | NoModel:
    return ModelSlot("rune", lambda: load_rune_network(manifest)).get(Deadline.after(LOAD_WAIT_S))


# --- comparing the numbers ---------------------------------------------------------------------


def test_the_stand_in_network_finds_arrows_so_the_comparison_means_something(stand_in, tmp_path):
    network = _new_model(_model_folder(tmp_path))
    assert isinstance(network, RuneNetwork)
    assert network.read(DEGENERATE["black"]) == ["left", "up", "right", "down"]
    found = [len(network.inspect(picture).found) for picture in SAVED.values()]
    assert min(found) >= 4
    assert max(found) > 4  # boxes from the noise too, moved by the picture


@pytest.mark.parametrize("name", [*SAVED, *DEGENERATE])
def test_the_same_numbers_on_a_stand_in_network(stand_in, tmp_path, name, capsys):
    picture = SAVED.get(name, DEGENERATE.get(name))
    manifest = _model_folder(tmp_path)
    legacy_model = legacy.RuneModel(str(tmp_path))
    network = _new_model(manifest)
    assert legacy_model.available is True
    assert isinstance(network, RuneNetwork)
    assert differences(name, legacy_model, network, picture) == []


# --- the real network --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def legacy_real():
    """Legacy's RuneModel on the real file, loaded once for the module."""
    model = legacy.RuneModel()
    if not model.available:
        pytest.skip(f"no rune model in this checkout: {model.problem}")
    return model


@pytest.fixture(scope="module")
def new_real(legacy_real):
    """maple_solver's network on the real file, through the manifest, loaded once for the module."""
    network = _new_model(MANIFEST)
    assert isinstance(network, RuneNetwork), network
    return network


@pytest.mark.model
def test_the_same_numbers_and_directions_on_every_saved_picture_with_the_real_network(legacy_real, new_real):
    found = []
    for name, picture in SAVED.items():
        found += differences(name, legacy_real, new_real, picture)
    assert found == []


@pytest.mark.model
def test_the_real_network_still_gives_pytorchs_answers(new_real):
    answers = json.loads((FIXTURES / "answers.json").read_text(encoding="utf-8"))
    letters = {"u": "up", "d": "down", "l": "left", "r": "right"}
    for name, answer in answers.items():
        assert new_real.read(SAVED[f"rune/{name}"]) == [letters[c] for c in answer], name


@pytest.mark.model
@pytest.mark.parametrize("name", list(DEGENERATE))
def test_the_same_numbers_on_degenerate_pictures_with_the_real_network(legacy_real, new_real, name):
    assert differences(name, legacy_real, new_real, DEGENERATE[name]) == []


# --- the files ---------------------------------------------------------------------------------


def _verdicts(folder: Path, manifest: Path):
    """(available, problem) of legacy and of the new loader for the same folder."""
    legacy_model = legacy.RuneModel(str(folder))
    new = _new_model(manifest)
    new_problem = new.detail if isinstance(new, NoModel) else ""
    return (legacy_model.available, legacy_model.problem), (not isinstance(new, NoModel), new_problem)


@pytest.mark.parametrize(
    ("model_bytes", "meta"),
    [
        (None, META),
        (LFS_POINTER, META),
        (b"stand-in", None),
        (b"stand-in", {key: value for key, value in META.items() if key != "anchors"}),
        (b"stand-in", dict(META, masks=[[0, 1, 2]])),
        (b"stand-in", dict(META, outputs=[], masks=[], scale_xy=[])),
        (b"stand-in", dict(META, masks=None)),
        (b"stand-in", dict(META, input="416")),
        (b"stand-in", ["not", "a", "dict"]),
        (b"stand-in", "{not json"),
    ],
    ids=[
        "no_model_file",
        "lfs_pointer",
        "no_rune_json",
        "rune_json_lacks_anchors",
        "rune_json_lengths",
        "rune_json_empty",
        "rune_json_masks_null",
        "rune_json_input_text",
        "rune_json_a_list",
        "rune_json_not_json",
    ],
)
def test_the_same_no_model_verdict_and_words(stand_in, tmp_path, capsys, model_bytes, meta):
    legacy_verdict, new_verdict = _verdicts(tmp_path, _model_folder(tmp_path, model_bytes, meta))
    assert legacy_verdict[0] is False
    assert new_verdict == legacy_verdict


def test_a_file_opencv_cannot_read_is_no_model_in_the_same_words(tmp_path, capsys):
    legacy_verdict, new_verdict = _verdicts(tmp_path, _model_folder(tmp_path, b"not an onnx file" * 100))
    assert legacy_verdict[0] is False
    assert new_verdict == legacy_verdict


def test_a_network_with_the_wrong_outputs_is_no_model_in_the_same_words(stand_in, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(StandIn, "forward", lambda self, names: [np.zeros((1, 5, 13, 13), np.float32) for _ in names])
    legacy_verdict, new_verdict = _verdicts(tmp_path, _model_folder(tmp_path))
    assert legacy_verdict[0] is False
    assert "does not fit" in legacy_verdict[1]
    assert new_verdict == legacy_verdict


@pytest.mark.parametrize(("field", "value"), [("conf", float("nan")), ("nms", float("nan")), ("scale_xy", None)])
def test_nan_in_rune_json_is_read_the_same_way(stand_in, tmp_path, capsys, field, value):
    meta = dict(META, **{field: value}) if value is not None else dict(META, scale_xy=[float("nan")] * 3)
    manifest = _model_folder(tmp_path, meta=json.dumps(meta))
    legacy_model = legacy.RuneModel(str(tmp_path))
    network = _new_model(manifest)
    assert legacy_model.available is True
    assert isinstance(network, RuneNetwork)
    for name in ("rune/crop_0_uurr.png", "rune/crop_5_none.png"):
        assert differences(name, legacy_model, network, SAVED[name]) == []


@pytest.mark.parametrize(
    "meta",
    [dict(META, anchors=[[10, 13], [16]] + META["anchors"][2:]), dict(META, masks=[[0, 1, 2], [3, 4, 5], [6, 7, 99]])],
    ids=["ragged_anchors", "mask_past_the_anchors"],
)
def test_a_rune_json_legacy_accepts_but_cannot_read_with_fails_at_the_first_read_on_both(
    stand_in, tmp_path, capsys, meta
):
    manifest = _model_folder(tmp_path, meta=meta)
    legacy_model = legacy.RuneModel(str(tmp_path))
    network = _new_model(manifest)
    assert legacy_model.available is True
    assert isinstance(network, RuneNetwork)
    crop = SAVED["rune/crop_0_uurr.png"]
    with pytest.raises((ValueError, IndexError)) as legacy_error:
        legacy_model.read(crop)
    with pytest.raises((ValueError, IndexError)) as new_error:
        network.read(crop)
    assert type(new_error.value) is type(legacy_error.value)
    assert str(new_error.value) == str(legacy_error.value)


@pytest.mark.model
def test_a_truncated_model_is_refused_by_its_size_where_legacy_got_opencvs_error(tmp_path, legacy_real, capsys):
    """The one expected difference: the manifest refuses a truncated file before OpenCV reads it."""
    with (ROOT / "assets" / "detection" / "rune" / META["model"]).open("rb") as handle:
        head = handle.read(TRUNCATED_BYTES)
    real = MANIFEST.read_text(encoding="utf-8")
    listed_size = int(re.search(r"size_bytes = (\d+)", real).group(1))
    manifest = _model_folder(tmp_path, head)
    legacy_verdict, new_verdict = _verdicts(tmp_path, manifest)
    assert legacy_verdict[0] is False
    assert new_verdict[0] is False
    assert new_verdict == legacy_verdict  # listed with its own (truncated) size and hash: OpenCV decides, as in legacy

    manifest.write_text(re.sub(r"size_bytes = \d+", f"size_bytes = {listed_size}", manifest.read_text()), "utf-8")
    new = _new_model(manifest)
    assert isinstance(new, NoModel)
    assert new.detail == f"model file {META['model']} has {TRUNCATED_BYTES} bytes, the manifest says {listed_size}"
    assert new.detail != legacy_verdict[1]


def test_the_load_lines_printed_are_the_same_but_for_the_time(stand_in, tmp_path, monkeypatch, capsys):
    manifest = _model_folder(tmp_path)
    legacy.RuneModel(str(tmp_path))
    legacy_lines = capsys.readouterr().out
    monkeypatch.setattr(rs, "MODELS_FILE", manifest)
    monkeypatch.setattr(rs, "_solver", None)
    assert isinstance(rs.local_model(), RuneNetwork)
    new_lines = capsys.readouterr().out
    time = re.compile(r"\d+\.\d s")
    assert time.sub("T s", new_lines) == time.sub("T s", legacy_lines)
    assert "Local model ready in" in new_lines



def test_the_no_model_line_printed_at_load_is_the_same(tmp_path, monkeypatch, capsys):
    manifest = _model_folder(tmp_path, LFS_POINTER)
    legacy.RuneModel(str(tmp_path))
    legacy_lines = capsys.readouterr().out
    monkeypatch.setattr(rs, "MODELS_FILE", manifest)
    monkeypatch.setattr(rs, "_solver", None)
    assert isinstance(rs.local_model(), NoModel)
    assert capsys.readouterr().out == legacy_lines
    assert "Local model not usable: model file" in legacy_lines


# --- the choice between the service and the model ------------------------------------------------


class Service(ThreadingHTTPServer):
    """A fake rune service on 127.0.0.1: every POST gets ``status`` and ``body`` after ``delay_s``."""

    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), ServiceHandler)
        self.status, self.body, self.delay_s = 200, b'{"prediction": "udlr"}', 0.0
        self.requests: list[tuple[str, bytes]] = []
        self.release = threading.Event()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"


class ServiceHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        self.server.requests.append((self.path, self.rfile.read(length)))
        if self.server.delay_s:
            self.server.release.wait(self.server.delay_s)
        self.send_response(self.server.status)
        self.send_header("Content-Length", str(len(self.server.body)))
        self.end_headers()
        self.wfile.write(self.server.body)

    def log_message(self, *args):
        pass


@pytest.fixture
def service() -> Iterator[Service]:
    server = Service()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.release.set()
        server.shutdown()
        server.server_close()
        thread.join(5)


def _refused_url() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{probe.getsockname()[1]}"


class Capture:
    """The capture's ``frame``: a fresh frame on every read, counted; None or an error on request."""

    def __init__(self, picture=None, *, frame=True, error=None, shape=FRAME_SHAPE):
        self.picture, self.has_frame, self.error, self.shape = picture, frame, error, shape
        self.reads = 0

    @property
    def frame(self):
        self.reads += 1
        if self.error is not None:
            raise self.error
        if not self.has_frame:
            return None
        frame = np.full(self.shape, self.reads * 10, np.uint8)
        if self.picture is not None:
            frame[RUNE_AREA] = self.picture
        return frame


def _gui(mode):
    return SimpleNamespace(settings=SimpleNamespace(auto=SimpleNamespace(auto_change_settings={"Rune Solver Mode": mode})))


def _run_both(monkeypatch, capsys, tmp_path, *, mode, url, model=True, capture_kwargs=None, timeout=None):
    """Run legacy's solve_rune and the adapter's on the same setup; what each returned, printed and asked."""
    capture_kwargs = capture_kwargs or {}
    folder = tmp_path / "model"
    manifest = _model_folder(folder, b"stand-in" if model else None)
    if timeout is not None:
        monkeypatch.setattr(legacy, "API_TIMEOUT_S", timeout)
        monkeypatch.setattr(rs, "API_TIMEOUT_S", timeout)

    monkeypatch.setattr(legacy, "_model", legacy.RuneModel(str(folder)))
    monkeypatch.setattr(legacy.config, "gui", _gui(mode))
    monkeypatch.setattr(legacy.local_settings, "get_rune_solver_url", lambda: url)
    monkeypatch.setattr(rs, "_solver", None)
    monkeypatch.setattr(rs, "MODELS_FILE", manifest)
    monkeypatch.setattr(config, "gui", _gui(mode), raising=False)
    monkeypatch.setattr(local_settings, "get_rune_solver_url", lambda: url)
    rs.local_model()
    capsys.readouterr()

    outcomes = []
    for side in (legacy, rs):
        capture = Capture(**capture_kwargs)
        monkeypatch.setattr(legacy.config if side is legacy else config, "capture", capture, raising=False)
        try:
            result = side.solve_rune()
        except Exception as error:  # noqa: BLE001 (an error is part of what is compared)
            result = f"raised {type(error).__name__}: {error}"
        outcomes.append((result, capsys.readouterr().out, capture.reads))
    return outcomes


SCENARIOS = {
    # name: (mode, service body or None for refused, status, delay, model arrows (None: no model))
    "api_good_answer": ("api", b'{"prediction": "udlr"}', 200, 0.0, "four"),
    "api_two_arrows_model_reads_four": ("api", b'{"prediction": "ul"}', 200, 0.0, "four"),
    "api_two_arrows_model_reads_none": ("api", b'{"prediction": "ul"}', 200, 0.0, "none"),
    "api_two_arrows_no_model": ("api", b'{"prediction": "ul"}', 200, 0.0, None),
    "api_timeout": ("api", b'{"prediction": "udlr"}', 200, SLOW_S, "four"),
    "api_refused": ("api", None, 200, 0.0, "four"),
    "api_refused_no_model": ("api", None, 200, 0.0, None),
    "api_not_json": ("api", b"<html>bad gateway</html>", 200, 0.0, "four"),
    "api_http_500": ("api", b"{}", 500, 0.0, "four"),
    "api_no_prediction": ("api", b'{"answer": "udlr"}', 200, 0.0, "four"),
    "api_empty_prediction": ("api", b'{"prediction": ""}', 200, 0.0, "four"),
    "api_null_prediction": ("api", b'{"prediction": null}', 200, 0.0, "none"),
    "api_reply_a_number": ("api", b"5", 200, 0.0, "four"),
    "api_prediction_a_number": ("api", b'{"prediction": 5}', 200, 0.0, "four"),
    "api_prediction_a_list": ("api", b'{"prediction": ["u", "d", "l", "r"]}', 200, 0.0, "four"),
    "api_mode_unset": (None, b'{"prediction": "udlr"}', 200, 0.0, "four"),
    "local_four": ("local", b'{"prediction": "rrrr"}', 200, 0.0, "four"),
    "local_two": ("local", b'{"prediction": "rrrr"}', 200, 0.0, "two"),
    "local_no_model_api_good": ("local", b'{"prediction": "rrrr"}', 200, 0.0, None),
    "local_no_model_api_refused": ("local", None, 200, 0.0, None),
    "local_read_fails": ("local", b'{"prediction": "rrrr"}', 200, 0.0, "fails"),
}


def _without_the_printed_prediction(outcome):
    """Legacy printed the prediction (``5``) and then raised; maple_solver raises before the caller can print it."""
    result, printed, reads = outcome
    assert result.startswith("raised TypeError")
    assert printed.startswith("5\n")
    return result, printed.removeprefix("5\n"), reads


# The differences between legacy and the adapter that are known and listed in docs/port-backlog.md.
KNOWN_DIFFERENCES = {"api_prediction_a_number": _without_the_printed_prediction}
CELLS = {
    "four": StandIn.cells,
    "two": StandIn.cells[:2],
    "none": (),
    "fails": StandIn.cells,
}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_solve_rune_gives_prints_and_asks_the_same(stand_in, service, monkeypatch, capsys, tmp_path, name):
    mode, body, status, delay_s, arrows = SCENARIOS[name]
    if arrows is not None:
        monkeypatch.setattr(StandIn, "cells", CELLS[arrows])
        monkeypatch.setattr(StandIn, "fail_reads", arrows == "fails")
    if body is not None:
        service.body, service.status, service.delay_s = body, status, delay_s
    url = service.url if body is not None else _refused_url()
    legacy_outcome, new_outcome = _run_both(
        monkeypatch, capsys, tmp_path, mode=mode, url=url, model=arrows is not None, timeout=QUICK_TIMEOUT_S
    )
    if name in KNOWN_DIFFERENCES:
        legacy_outcome = KNOWN_DIFFERENCES[name](legacy_outcome)
    assert new_outcome == legacy_outcome
    if body is not None and mode != "local":
        half = len(service.requests) // 2
        assert len(service.requests) % 2 == 0
        assert half > 0
        assert service.requests[:half] == service.requests[half:]  # the same paths and PNGs, byte for byte


def test_a_connect_timeout_is_a_timeout_on_both(stand_in, service, monkeypatch, capsys, tmp_path):
    import requests

    def post(*args, **kwargs):
        raise requests.exceptions.ConnectTimeout("connect timed out")

    monkeypatch.setattr(requests, "post", post)
    legacy_outcome, new_outcome = _run_both(monkeypatch, capsys, tmp_path, mode="api", url=service.url)
    assert "[Rune] Request to rune solver timed out" in legacy_outcome[1]
    assert new_outcome == legacy_outcome


@pytest.mark.parametrize(
    "capture_kwargs",
    [{"frame": False}, {"error": RuntimeError("capture gone")}, {"shape": (100, 100, 3)}],
    ids=["no_frame", "capture_raises", "frame_smaller_than_the_rune_area"],
)
@pytest.mark.parametrize("mode", ["api", "local"])
def test_no_usable_crop_gives_the_same(stand_in, service, monkeypatch, capsys, tmp_path, capture_kwargs, mode):
    legacy_outcome, new_outcome = _run_both(
        monkeypatch, capsys, tmp_path, mode=mode, url=service.url, capture_kwargs=capture_kwargs
    )
    assert new_outcome == legacy_outcome


def test_a_mode_read_that_raises_counts_as_api_mode(stand_in, service, monkeypatch, capsys, tmp_path):
    legacy_outcome, new_outcome = _run_both(monkeypatch, capsys, tmp_path, mode="api", url=service.url)
    monkeypatch.setattr(legacy.config, "gui", None)
    monkeypatch.setattr(config, "gui", None, raising=False)
    assert rs._get_solver_mode() == legacy._get_solver_mode() == "api"
    assert new_outcome == legacy_outcome


@pytest.mark.model
def test_solve_rune_in_local_mode_gives_the_same_directions_on_the_saved_crops(
    legacy_real, new_real, service, monkeypatch, capsys
):
    """The real network behind both: each saved crop placed in the rune area of a frame."""
    monkeypatch.setattr(legacy, "_model", legacy_real)
    monkeypatch.setattr(legacy.config, "gui", _gui("local"))
    monkeypatch.setattr(config, "gui", _gui("local"), raising=False)
    adapter_solver = rs._make_solver()
    monkeypatch.setattr(rs, "_solver", RuneSolver(ModelSlot("rune", lambda: new_real), adapter_solver.api))
    unequal = []
    for name in sorted(n for n in SAVED if n.startswith("rune/")):
        outcomes = []
        for side, side_config in ((legacy, legacy.config), (rs, config)):
            monkeypatch.setattr(side_config, "capture", Capture(SAVED[name]), raising=False)
            outcomes.append((side.solve_rune(), capsys.readouterr().out))
        if outcomes[0] != outcomes[1]:
            unequal.append((name, outcomes))
    assert unequal == []
    assert service.requests == []


def test_the_reference_is_the_legacy_baseline_copy():
    """Guard against an edit: the verbatim parts still hold legacy's own lines."""
    text = Path(legacy.__file__).read_text(encoding="utf-8")
    assert text.count("# reference: ") == 4
    assert "def _solve_api():" in text
    assert "LFS_POINTER_HEAD = b'version https://git-lfs'" in text
    assert not glob.glob(str(ROOT / "src" / "detection" / "rune_model.py"))
    assert os.path.isfile(rs.MODELS_FILE)
