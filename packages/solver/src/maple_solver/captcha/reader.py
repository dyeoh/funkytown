"""Read the v255 Lie Detector captcha strip with three small networks, on the CPU through OpenCV's DNN module.

The strip is animated: the answer letters swing together in a small loop and fade in and
out, each on its own clock, among faded copies of the answer, blinking lines and grain. One
frame never shows the whole answer, so a reading is a run of frames (``READ_FRAMES`` of
them, about 2.5 s).

Three small networks read it (trained in the research repository, lie_detector/ocr: on
simulated strips, then on the recorded real ones). Each is two ONNX files: ``frames`` turns
every frame into features per strip column, ``head`` scores every letter per column from
those features fused over the frames (the mean and the mean of the strongest quarter, so a
letter that is vivid in few frames still counts). The answer is chosen in ``answer``.

The eight letters whose capital is the small form drawn bigger (c o s u v w x z) are one
class each and are answered in lower case.

The files are listed in the model manifest as ``captcha_<network>_frames`` and
``captcha_<network>_head``, all with the reader's settings file (``reader.json``: the
charset, the fusion's ``top_share`` and the networks' names). Ported from the legacy
``src/detection/captcha_solver.py``; the parity tests in ``tests/parity/test_captcha_parity.py``
hold it to that code.
"""

from __future__ import annotations

import json
import math
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol, cast

import cv2
import numpy as np
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, Clock
from numpy.typing import NDArray

from ..loading import describe
from ..manifest import ModelError, ModelFault, ModelManifest, check_file, read_manifest
from .answer import NAME_SEARCH_S, NO_READING, CaptchaReading, name_answer, vote
from .ctc import LogProbs, fuse, log_softmax
from .names import NameList

log = get_logger(__name__)

CAPTCHA_MODEL_ID = "captcha"
PARTS = ("frames", "head")
MODEL_W, MODEL_H = 192, 48
READ_FRAMES = 70  # frames of one reading: what the networks were tested with
PIXEL_SCALE = 1 / 255.0
COLOUR_CHANNELS = 3
SETTINGS_KEYS = ("charset", "top_share", "models")
MS_PER_S = 1000.0

Picture = NDArray[Any]
StripBox = tuple[int, int, int, int]  # x, y, width, height in client pixels


class Net(Protocol):
    """What a network part needs: OpenCV's ``cv2.dnn.Net``, or a stand-in in tests."""

    def setInput(self, blob: NDArray[np.float32], /) -> None:  # noqa: N802 (OpenCV's name)
        """Set the input of the next ``forward``."""
        ...

    def forward(self) -> NDArray[Any]:
        """The output for the input set last."""
        ...


@dataclass(frozen=True)
class ReaderSettings:
    """What ``reader.json`` holds: the letters of classes 1.., the fusion's top share and the networks' names."""

    charset: str
    top_share: float
    networks: tuple[str, ...]


class NetworkClassesError(ModelError):
    """A network scores another number of classes than the settings' letters and the blank."""

    def __init__(self, network: str, classes: int, letters: int) -> None:
        detail = f"captcha network {network!r} has {classes} classes, reader.json {letters} letters and the blank"
        super().__init__(ModelFault.UNREADABLE, detail)
        self.network = network
        self.classes = classes


class CaptchaNetwork:
    """One trained network: the frames of a reading -> log-probability of each class per column."""

    def __init__(self, frames: Net, head: Net, top_share: float) -> None:
        self._frames = frames
        self._head = head
        self._top_share = top_share

    def log_probs(self, blob: NDArray[np.float32]) -> LogProbs:
        """``blob``: T x 3 x MODEL_H x MODEL_W (BGR 0..1) -> W x classes."""
        self._frames.setInput(blob)
        features = self._frames.forward()
        self._head.setInput(fuse(features, self._top_share))
        logits = self._head.forward()[0, :, 0, :].T
        return log_softmax(logits)


class CaptchaReader:
    """The trained networks together. Safe to call from several threads."""

    def __init__(
        self,
        networks: Sequence[CaptchaNetwork],
        settings: ReaderSettings,
        *,
        clock: Clock = SYSTEM_CLOCK,
        name_search_s: float = NAME_SEARCH_S,
    ) -> None:
        self.settings = settings
        self._networks = tuple(networks)
        self._clock = clock
        self._name_search_s = name_search_s
        self._lock = threading.Lock()  # a cv2.dnn net keeps its input and layers between calls

    @property
    def charset(self) -> str:
        """The letters of classes 1.. (class 0 is the blank)."""
        return self.settings.charset

    def read(self, strips: Sequence[Picture], *, names: NameList | None = None) -> CaptchaReading:
        """The reading of ``strips``, the MODEL_H x MODEL_W BGR crops of one reading in order.

        With ``names``, ``listed`` is the answer with the names weighed in; without, it is ''.
        No strips is ``NO_READING``. OpenCV's errors are not caught.
        """
        if len(strips) == 0:
            return NO_READING
        started = self._clock.now()
        log_probs = self.log_probs(strips)
        reading = vote(log_probs, self.charset)
        if names is not None:
            listed = name_answer(
                log_probs, self.charset, reading, names, clock=self._clock, time_limit_s=self._name_search_s
            )
            reading = replace(reading, listed=listed.text, names_timed_out=listed.timed_out)
        read_ms = round((self._clock.now() - started) * MS_PER_S, 1)
        log.info(
            "solver.captcha_read",
            frame_count=len(strips),
            answer=reading.answer,
            agreement=round(reading.agreement, 3),
            listed=reading.listed,
            read_ms=read_ms,
        )
        return reading

    def log_probs(self, strips: Sequence[Picture]) -> list[LogProbs]:
        """Each network's W x classes log-probabilities for ``strips`` (at least one)."""
        blob = strip_blob(strips)
        with self._lock:
            return [network.log_probs(blob) for network in self._networks]


def strip_blob(strips: Sequence[Picture]) -> NDArray[Any]:
    """The networks' input: T x 3 x MODEL_H x MODEL_W, BGR scaled to 0..1 (each strip resized if it differs)."""
    return cv2.dnn.blobFromImages(list(strips), PIXEL_SCALE, (MODEL_W, MODEL_H), swapRB=False, crop=False)


def crop_strip(frame: Picture, strip_box: StripBox) -> Picture:
    """The strip at ``strip_box`` in ``frame``, resized to the networks' input (BGR uint8)."""
    x, y, w, h = strip_box
    return cv2.resize(frame[y : y + h, x : x + w], (MODEL_W, MODEL_H), interpolation=cv2.INTER_LINEAR)


def network_entry_id(model_id: str, network: str, part: str) -> str:
    """The manifest id of one file of the reader, e.g. ``captcha_a_frames``."""
    return f"{model_id}_{network}_{part}"


def load_captcha_reader(
    manifest: Path,
    model_id: str = CAPTCHA_MODEL_ID,
    *,
    read_net: Callable[[str], Net] | None = None,
    clock: Clock = SYSTEM_CLOCK,
    name_search_s: float = NAME_SEARCH_S,
) -> CaptchaReader:
    """The reader whose files ``manifest`` lists under ``model_id``, checked; ``ModelError`` says why not.

    Order: the manifest, the settings file (the one the manifest gives for every
    ``<model_id>_*`` entry), every network file against the manifest (present, not a Git LFS
    pointer, size, sha256), then each network in turn, read by OpenCV and run on one and on
    ``READ_FRAMES`` black frames: it must score the settings' letters and the blank. A missing
    settings file, a settings file that names no network or a missing network file is fault
    ``MISSING``. ``read_net`` stands in for OpenCV in tests; ``clock`` and ``name_search_s`` go to the reader.
    """
    listed = read_manifest(manifest)
    settings = read_reader_settings(reader_settings_path(listed, model_id))
    entries = [[listed.entry(network_entry_id(model_id, name, part)) for part in PARTS] for name in settings.networks]
    for pair in entries:
        for entry in pair:
            check_file(entry)
    reader = read_net or _read_onnx
    networks: list[CaptchaNetwork] = []
    try:
        for name, (frames, head) in zip(settings.networks, entries, strict=True):
            network = CaptchaNetwork(reader(str(frames.file)), reader(str(head.file)), settings.top_share)
            check_classes(network, name, settings)
            networks.append(network)
    except cv2.error as error:
        raise ModelError(ModelFault.UNREADABLE, describe(error)) from error
    return CaptchaReader(networks, settings, clock=clock, name_search_s=name_search_s)


def reader_settings_path(manifest: ModelManifest, model_id: str) -> Path:
    """The settings file that every ``<model_id>_*`` entry of ``manifest`` names; ``ModelError`` if they differ."""
    prefix = f"{model_id}_"
    entries = [entry for entry in manifest.models if entry.model_id.startswith(prefix)]
    if not entries:
        raise ModelError(ModelFault.MANIFEST, f"{manifest.path.name} lists no model '{prefix}*'")
    paths = {entry.settings for entry in entries}
    path = paths.pop()
    if paths or path is None:
        wrong = f"{manifest.path.name}: the '{prefix}*' models must name one settings file"
        raise ModelError(ModelFault.MANIFEST, wrong)
    return path


def read_reader_settings(path: Path) -> ReaderSettings:
    """The settings in ``path`` (``reader.json``); a missing file or one that names no network is ``MISSING``."""
    if not path.is_file():
        raise ModelError(ModelFault.MISSING, f"{path.name} is missing")
    try:
        with path.open(encoding="utf-8") as handle:
            meta: Any = json.load(handle)
    except (OSError, ValueError) as error:
        raise ModelError(ModelFault.SETTINGS, f"{path.name}: {describe(error)}") from error
    settings = _parse_settings(meta, path.name)
    if not settings.networks:
        raise ModelError(ModelFault.MISSING, f"{path.name} names no networks")
    return settings


def check_classes(network: CaptchaNetwork, name: str, settings: ReaderSettings) -> None:
    """Run ``network`` on one and on ``READ_FRAMES`` black frames; it must score the letters and the blank."""
    classes = 0
    for frames in (1, READ_FRAMES):
        classes = network.log_probs(np.zeros((frames, COLOUR_CHANNELS, MODEL_H, MODEL_W), np.float32)).shape[1]
    if classes != len(settings.charset) + 1:
        raise NetworkClassesError(name, classes, len(settings.charset))


def _parse_settings(meta: Any, name: str) -> ReaderSettings:
    if not isinstance(meta, dict):
        raise ModelError(ModelFault.SETTINGS, f"{name} is not a JSON object")
    table = cast("dict[str, Any]", meta)
    missing = [key for key in SETTINGS_KEYS if key not in table]
    if missing:
        raise ModelError(ModelFault.SETTINGS, f"{name} lacks {', '.join(missing)}")
    charset: Any = table["charset"]
    top_share: Any = table["top_share"]
    networks: Any = table["models"]
    if not isinstance(charset, str) or not _is_number(top_share):
        raise ModelError(ModelFault.SETTINGS, f"{name}: charset must be text and top_share a number")
    if not isinstance(networks, list) or not all(isinstance(network, str) for network in cast("list[Any]", networks)):
        raise ModelError(ModelFault.SETTINGS, f"{name}: models must be a list of names")
    return ReaderSettings(charset, top_share, tuple(cast("list[str]", networks)))


def _is_number(value: object) -> bool:
    """A finite number: JSON as Python reads it also has NaN and Infinity, and a flag is an int."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _read_onnx(path: str) -> Net:
    return cv2.dnn.readNetFromONNX(path)
