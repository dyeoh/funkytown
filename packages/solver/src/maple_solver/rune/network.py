"""The rune arrows read by the YOLO network, on the CPU through OpenCV's DNN module.

The network is the rune service's YOLOv4-mish (four classes: arrow up, down,
left, right), exported to ONNX in the research repository up to its three raw
outputs. OpenCV runs those as PyTorch does, but not the box decoding the stock
export puts inside the model (0 of 40 answers right), so the decoding is done
here in numpy, followed by what the service does with the boxes: a confidence
threshold, NMS per class, and the classes read off from left to right.

The picture goes in as the service gets it: the rune crop in the capture's BGR
order, stretched to the network's square input, 0..1.

The numbers come from the model's settings file (``rune.json``, beside the
model) and are taken as they are written there, as the legacy bot took them.
Ported from the legacy ``src/detection/rune_model.py``; the parity tests in
``tests/parity/test_rune_parity.py`` hold it to that code.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypeGuard, cast

import cv2
import numpy as np
from numpy.typing import NDArray

from ..loading import describe
from ..manifest import ModelError, ModelFault, check_file, read_manifest

RUNE_MODEL_ID = "rune"
SETTINGS_KEYS = ("model", "input", "classes", "anchors", "masks", "scale_xy", "outputs", "conf", "nms")
BOX_FIELDS = 5  # x, y, w, h, objectness; the class scores follow
LOGIT_LIMIT = 50.0  # raw outputs are clipped to this before exp()
COLOUR_CHANNELS = 3
PICTURE_DIMS = 3  # rows, columns, channels
HEAD_DIMS = 3  # anchors * fields, rows, columns
PIXEL_MAX = 255.0

Picture = NDArray[Any]
Boxes = NDArray[np.float32]  # N x 4: x1, y1, x2, y2 in 0..1
Scores = NDArray[np.float32]  # N x classes
Arrow = tuple[float, float, float, float, float, int]  # x1, y1, x2, y2 in 0..1, confidence, class index


class Network(Protocol):
    """What the solver needs of a network: OpenCV's ``cv2.dnn.Net``, or a stand-in in tests."""

    def setInput(self, blob: NDArray[np.float32], /) -> None:  # noqa: N802 (OpenCV's name)
        """Set the input of the next ``forward``."""
        ...

    def forward(self, names: list[str], /) -> Sequence[NDArray[Any]]:
        """The named outputs for the input set last."""
        ...


@dataclass(frozen=True)
class RuneSettings:
    """What ``rune.json`` holds: the network's input size, classes, anchors and the service's thresholds.

    The values are kept as the file has them (lists from JSON), as the legacy bot kept them.
    """

    model: str
    input_px: Any
    classes: Sequence[str]
    anchors: Sequence[Sequence[float]]
    masks: Sequence[Sequence[int]]
    scale_xy: Sequence[float]
    outputs: Sequence[str]
    conf: Any
    nms: Any


@dataclass(frozen=True)
class RuneDetections:
    """Everything one read worked out, for tests and live checks; ``directions`` is the answer."""

    heads: tuple[NDArray[np.float32], ...]
    boxes: NDArray[np.float32]
    scores: NDArray[np.float32]
    found: tuple[Arrow, ...]
    directions: tuple[str, ...]


class RuneNetwork:
    """A loaded rune network with its settings. Safe to call from several threads."""

    def __init__(self, net: Network, settings: RuneSettings) -> None:
        self.settings = settings
        self._net = net
        self._lock = threading.Lock()  # a cv2.dnn net keeps its input and layers between calls

    def read(self, crop: Picture | None) -> list[str]:
        """Arrow directions in ``crop`` from left to right, e.g. ``['up', 'left', 'down', 'right']``.

        Every arrow the network finds is returned, so the list can be shorter or
        longer than four: the caller decides what to do with that. A picture that
        is not a colour crop reads as nothing. OpenCV's errors are not caught.
        """
        detections = self.inspect(crop)
        if detections is None:
            return []
        return list(detections.directions)

    def inspect(self, crop: Picture | None) -> RuneDetections | None:
        """The read with every step's numbers; None when ``crop`` is not a colour crop."""
        if not is_colour_picture(crop):
            return None
        settings = self.settings
        with self._lock:
            heads = forward(self._net, settings, crop)
        boxes, scores = decode(heads, settings)
        found = detect(boxes, scores, settings.conf, settings.nms)
        directions = tuple(settings.classes[index] for index in left_to_right(found))
        return RuneDetections(tuple(heads), boxes, scores, tuple(found), directions)


def load_rune_network(
    manifest: Path, model_id: str = RUNE_MODEL_ID, *, read_net: Callable[[str], Network] | None = None
) -> RuneNetwork:
    """The rune network that ``manifest`` lists as ``model_id``, checked; ``ModelError`` says why not.

    Order: the manifest, the settings file, the model file against the manifest
    (present, not a Git LFS pointer, size, sha256), then the network itself and
    one black picture through it. ``read_net`` stands in for OpenCV in tests.
    """
    entry = read_manifest(manifest).entry(model_id)
    if entry.settings is None:
        raise ModelError(ModelFault.SETTINGS, f"{manifest.name} names no settings file for '{model_id}'")
    settings = read_settings(entry.settings)
    if settings.model != entry.file.name:
        raise ModelError(
            ModelFault.SETTINGS, f"{entry.settings.name} names {settings.model}, {manifest.name} {entry.file.name}"
        )
    check_file(entry)
    reader = read_net or _read_onnx
    try:
        net = reader(str(entry.file))
        self_test(net, settings)
    except cv2.error as error:
        raise ModelError(ModelFault.UNREADABLE, describe(error)) from error
    return RuneNetwork(net, settings)


def read_settings(path: Path) -> RuneSettings:
    """The settings in ``path`` (``rune.json``), checked for what the decoding needs, as legacy checked them."""
    try:
        return _parse_settings(path)
    except ModelError:
        raise
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise ModelError(ModelFault.SETTINGS, describe(error)) from error


def _parse_settings(path: Path) -> RuneSettings:
    name = path.name
    if not path.is_file():
        raise ModelError(ModelFault.SETTINGS, f"{name} is missing")
    with path.open(encoding="utf-8") as handle:
        meta: Any = json.load(handle)
    missing = [key for key in SETTINGS_KEYS if key not in meta]
    if missing:
        raise ModelError(ModelFault.SETTINGS, f"{name} lacks {', '.join(missing)}")
    if not len(meta["masks"]) == len(meta["scale_xy"]) == len(meta["outputs"]):
        raise ModelError(ModelFault.SETTINGS, f"{name}: masks, scale_xy and outputs differ in length")
    if not meta["outputs"] or not meta["classes"] or not meta["input"] > 0:
        raise ModelError(ModelFault.SETTINGS, f"{name}: outputs, classes or input is empty")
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


def forward(net: Network, settings: RuneSettings, crop: Picture) -> list[NDArray[np.float32]]:
    """The network's raw outputs for ``crop``, one array per output (anchors * fields x H x W)."""
    size = settings.input_px
    sized = cv2.resize(crop, (size, size))
    blob = np.ascontiguousarray(sized.transpose(2, 0, 1)[None], dtype=np.float32) / PIXEL_MAX
    net.setInput(blob)
    return [head[0] for head in net.forward(list(settings.outputs))]


def self_test(net: Network, settings: RuneSettings) -> None:
    """One black picture through the network: the outputs must be what the decoding expects."""
    size = settings.input_px
    heads = forward(net, settings, np.zeros((size, size, COLOUR_CHANNELS), np.uint8))
    fields = BOX_FIELDS + len(settings.classes)
    for head, mask in zip(heads, settings.masks, strict=True):
        if head.ndim != HEAD_DIMS or head.shape[0] != len(mask) * fields:
            wanted = f"{len(mask)} anchors x {fields} fields"
            raise ModelError(ModelFault.UNREADABLE, f"model output {head.shape} does not fit {wanted}")


def decode(heads: Sequence[NDArray[np.float32]], settings: RuneSettings) -> tuple[Boxes, Scores]:
    """Raw network outputs -> (boxes N x 4 as x1, y1, x2, y2 in 0..1, scores N x classes).

    ``heads``: one array per output, anchors * (5 + classes) x H x W. Per anchor
    and grid cell the network gives the box centre (relative to the cell,
    stretched by scale_xy), its size (relative to the anchor), an objectness
    and a score per class; a class's confidence is its score times the
    objectness.
    """
    size = float(settings.input_px)
    anchors = np.asarray(settings.anchors, np.float32)
    classes = len(settings.classes)
    boxes: list[NDArray[np.float32]] = []
    scores: list[NDArray[np.float32]] = []
    for head, mask, scale in zip(heads, settings.masks, settings.scale_xy, strict=True):
        _channels, rows, cols = head.shape
        cells = head.reshape(len(mask), BOX_FIELDS + classes, rows, cols)
        grid_x, grid_y = np.meshgrid(np.arange(cols, dtype=np.float32), np.arange(rows, dtype=np.float32))
        centre_x = (_sigmoid(cells[:, 0]) * scale - 0.5 * (scale - 1) + grid_x) / cols
        centre_y = (_sigmoid(cells[:, 1]) * scale - 0.5 * (scale - 1) + grid_y) / rows
        anchor_w, anchor_h = anchors[mask][:, 0, None, None], anchors[mask][:, 1, None, None]
        width = np.exp(np.clip(cells[:, 2], -LOGIT_LIMIT, LOGIT_LIMIT)) * anchor_w / size
        height = np.exp(np.clip(cells[:, 3], -LOGIT_LIMIT, LOGIT_LIMIT)) * anchor_h / size
        corners = [centre_x - width / 2, centre_y - height / 2, centre_x + width / 2, centre_y + height / 2]
        boxes.append(np.stack(corners, axis=-1).reshape(-1, 4))
        confidence = _sigmoid(cells[:, BOX_FIELDS:]) * _sigmoid(cells[:, BOX_FIELDS - 1 : BOX_FIELDS])
        scores.append(confidence.transpose(0, 2, 3, 1).reshape(-1, classes))
    return np.concatenate(boxes), np.concatenate(scores)


def detect(boxes: NDArray[np.float32], scores: NDArray[np.float32], conf: float, nms: float) -> list[Arrow]:
    """The arrows among the boxes: ``[(x1, y1, x2, y2, confidence, class index)]``.

    A box counts for its best class when that confidence is above ``conf``; per
    class, a box that overlaps a more confident one by more than ``nms`` (IoU)
    is dropped.
    """
    best = scores.max(axis=1)
    best_class = scores.argmax(axis=1)
    confident = best > conf
    found: list[Arrow] = []
    for index in range(scores.shape[1]):
        chosen = confident & (best_class == index)
        class_boxes, class_conf = boxes[chosen], best[chosen]
        kept = nms_keep(class_boxes, class_conf, nms)
        found.extend(_arrow(class_boxes[keep], class_conf[keep], index) for keep in kept)
    return found


def left_to_right(found: Sequence[Arrow]) -> list[int]:
    """Class indices of the arrows by their left edge, as the service orders them.

    The service keys the arrows by their left edge, so of two with the very
    same edge the later one stays; kept the same here.
    """
    by_left: dict[float, int] = {}
    for arrow in found:
        by_left[arrow[0]] = arrow[5]
    return [by_left[left] for left in sorted(by_left)]


def nms_keep(boxes: NDArray[np.float32], confidences: NDArray[np.float32], limit: float) -> list[int]:
    """Indices of the boxes kept by non-maximum suppression, most confident first."""
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1) * (y2 - y1)
    order = confidences.argsort()[::-1]
    keep: list[int] = []
    while order.size > 0:
        first, others = order[0], order[1:]
        keep.append(int(first))
        width = np.maximum(0.0, np.minimum(x2[first], x2[others]) - np.maximum(x1[first], x1[others]))
        height = np.maximum(0.0, np.minimum(y2[first], y2[others]) - np.maximum(y1[first], y1[others]))
        overlap = width * height
        with np.errstate(divide="ignore", invalid="ignore"):
            iou = overlap / (areas[first] + areas[others] - overlap)
        order = others[np.nan_to_num(iou) <= limit]
    return keep


def is_colour_picture(picture: Picture | None) -> TypeGuard[Picture]:
    """True for a non-empty picture with three colour channels."""
    if picture is None or picture.ndim != PICTURE_DIMS:
        return False
    return picture.shape[2] == COLOUR_CHANNELS and picture.size > 0


def _arrow(box: NDArray[np.float32], confidence: np.float32, index: int) -> Arrow:
    x1, y1, x2, y2 = box.tolist()
    return (x1, y1, x2, y2, float(confidence), index)


def _sigmoid(values: NDArray[np.float32]) -> NDArray[np.float32]:
    # float32 stays float32 next to a Python float (numpy 2); the stubs say float64
    return cast("NDArray[np.float32]", 1.0 / (1.0 + np.exp(-np.clip(values, -LOGIT_LIMIT, LOGIT_LIMIT))))


def _read_onnx(path: str) -> Network:
    return cv2.dnn.readNetFromONNX(path)
