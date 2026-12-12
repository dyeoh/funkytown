"""Rune arrows read by the YOLO network, inside the bot.

The network is the rune service's YOLOv4-mish (four classes: arrow up, down,
left, right), exported to ONNX in the research repo (rune_onnx.py) up to its
three raw outputs. OpenCV runs those as PyTorch does, but not the box
decoding the stock export puts inside the model (0 of 40 answers right), so
the decoding is done here in numpy, followed by what the service does with
the boxes: a confidence threshold, NMS per class, and the classes read off
from left to right.

The picture goes in as the service gets it: the rune crop in the capture's
BGR order (the API path swaps the colours twice), stretched to the network's
square input, 0..1.

The model file is 256 MB and comes through Git LFS. Without git-lfs a
checkout holds a small text pointer in its place: that, like a missing file,
is "no model" (``available`` False, ``problem`` says why).

Pure CV / model code: no input, no capture. The solver that picks between
this and the API is src/modules/rune_solver.py.
"""

import json
import os
import threading
import time

import cv2
import numpy as np

MODEL_DIR = os.path.join(os.path.dirname(__file__), '../../assets/detection/rune')
# model file, input size, classes, anchors, masks, scale_xy, outputs, conf, nms
META_FILE = 'rune.json'
LFS_POINTER_HEAD = b'version https://git-lfs'
BOX_FIELDS = 5                      # x, y, w, h, objectness; the class scores follow
LOGIT_LIMIT = 50.0                  # raw outputs are clipped to this before exp()


class RuneModelError(Exception):
    """The model cannot be used; the message says why."""


class RuneModel:
    """The rune network and its settings, loaded once."""

    def __init__(self, model_dir=MODEL_DIR):
        self.available = False
        self.problem = ''
        self._net = None
        self._meta = None
        self._lock = threading.Lock()       # a cv2.dnn net keeps its input and layers between calls
        started = time.perf_counter()
        try:
            meta = load_meta(model_dir)
            net = load_net(os.path.join(model_dir, meta['model']))
            self_test(net, meta)
        except Exception as error:          # whatever is wrong with the files: no model, never a crash
            self.problem = str(error).strip() or type(error).__name__
            print(f"[Rune] Local model not usable: {self.problem}")
            return
        self._net, self._meta = net, meta
        self.available = True
        print(f"[Rune] Local model ready in {time.perf_counter() - started:.1f} s")

    def read(self, crop_bgr):
        """Arrow directions in CROP_BGR from left to right, e.g. ['up', 'left', 'down', 'right'].

        Every arrow the network finds is returned, so the list can be shorter
        or longer than four: the caller decides what to do with that.
        """
        if self._net is None or self._meta is None or not _is_colour_picture(crop_bgr):
            return []
        meta = self._meta
        with self._lock:
            heads = forward(self._net, meta, crop_bgr)
        boxes, scores = decode(heads, meta)
        found = detect(boxes, scores, meta['conf'], meta['nms'])
        return [meta['classes'][index] for index in left_to_right(found)]


def forward(net, meta, crop_bgr):
    """The network's raw outputs for CROP_BGR, one array per output (anchors * fields x H x W)."""
    size = meta['input']
    sized = cv2.resize(crop_bgr, (size, size))
    blob = np.ascontiguousarray(sized.transpose(2, 0, 1)[None], dtype=np.float32) / 255.0
    net.setInput(blob)
    return [head[0] for head in net.forward(meta['outputs'])]


def self_test(net, meta):
    """One black picture through the network: the outputs must be what the decoding expects."""
    size = meta['input']
    heads = forward(net, meta, np.zeros((size, size, 3), np.uint8))
    fields = BOX_FIELDS + len(meta['classes'])
    for head, mask in zip(heads, meta['masks'], strict=True):
        if head.ndim != 3 or head.shape[0] != len(mask) * fields:
            wanted = f"{len(mask)} anchors x {fields} fields"
            raise RuneModelError(f"model output {head.shape} does not fit {wanted}")


def load_meta(model_dir):
    """The settings in META_FILE, checked for what the decoding needs."""
    path = os.path.join(model_dir, META_FILE)
    if not os.path.isfile(path):
        raise RuneModelError(f"{META_FILE} is missing")
    with open(path, encoding='utf-8') as file:
        meta = json.load(file)
    wanted = ('model', 'input', 'classes', 'anchors', 'masks', 'scale_xy', 'outputs', 'conf', 'nms')
    missing = [key for key in wanted if key not in meta]
    if missing:
        raise RuneModelError(f"{META_FILE} lacks {', '.join(missing)}")
    if not len(meta['masks']) == len(meta['scale_xy']) == len(meta['outputs']):
        raise RuneModelError(f"{META_FILE}: masks, scale_xy and outputs differ in length")
    if not meta['outputs'] or not meta['classes'] or not meta['input'] > 0:
        raise RuneModelError(f"{META_FILE}: outputs, classes or input is empty")
    return meta


def load_net(path):
    """The ONNX network at PATH; a missing file or a Git LFS pointer is a RuneModelError."""
    if not os.path.isfile(path):
        raise RuneModelError(f"model file {os.path.basename(path)} is missing")
    with open(path, 'rb') as file:
        head = file.read(len(LFS_POINTER_HEAD))
    if head == LFS_POINTER_HEAD:
        raise RuneModelError(f"model file {os.path.basename(path)} is a Git LFS pointer (run 'git lfs pull')")
    return cv2.dnn.readNetFromONNX(path)


def decode(heads, meta):
    """Raw network outputs -> (boxes N x 4 as x1, y1, x2, y2 in 0..1, scores N x classes).

    HEADS: one array per output, anchors * (5 + classes) x H x W. Per anchor
    and grid cell the network gives the box centre (relative to the cell,
    stretched by scale_xy), its size (relative to the anchor), an objectness
    and a score per class; a class's confidence is its score times the
    objectness.
    """
    size = float(meta['input'])
    anchors = np.asarray(meta['anchors'], np.float32)
    classes = len(meta['classes'])
    boxes, scores = [], []
    for head, mask, scale in zip(heads, meta['masks'], meta['scale_xy'], strict=True):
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
        confidence = _sigmoid(cells[:, BOX_FIELDS:]) * _sigmoid(cells[:, BOX_FIELDS - 1:BOX_FIELDS])
        scores.append(confidence.transpose(0, 2, 3, 1).reshape(-1, classes))
    return np.concatenate(boxes), np.concatenate(scores)


def detect(boxes, scores, conf, nms):
    """The arrows among the boxes: [(x1, y1, x2, y2, confidence, class index)].

    A box counts for its best class when that confidence is above CONF; per
    class, a box that overlaps a more confident one by more than NMS (IoU)
    is dropped.
    """
    best = scores.max(axis=1)
    best_class = scores.argmax(axis=1)
    confident = best > conf
    found = []
    for index in range(scores.shape[1]):
        chosen = confident & (best_class == index)
        class_boxes, class_conf = boxes[chosen], best[chosen]
        for keep in _nms(class_boxes, class_conf, nms):
            found.append((*class_boxes[keep].tolist(), float(class_conf[keep]), index))
    return found


def left_to_right(found):
    """Class indices of the arrows by their left edge, as the service orders them.

    The service keys the arrows by their left edge, so of two with the very
    same edge the later one stays; kept the same here.
    """
    by_left = {}
    for arrow in found:
        by_left[arrow[0]] = arrow[5]
    return [by_left[left] for left in sorted(by_left)]


def _nms(boxes, confidences, limit):
    """Indices of the boxes kept, most confident first."""
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1) * (y2 - y1)
    order = confidences.argsort()[::-1]
    keep = []
    while order.size > 0:
        first, others = order[0], order[1:]
        keep.append(int(first))
        width = np.maximum(0.0, np.minimum(x2[first], x2[others]) - np.maximum(x1[first], x1[others]))
        height = np.maximum(0.0, np.minimum(y2[first], y2[others]) - np.maximum(y1[first], y1[others]))
        overlap = width * height
        with np.errstate(divide='ignore', invalid='ignore'):
            iou = overlap / (areas[first] + areas[others] - overlap)
        order = others[np.nan_to_num(iou) <= limit]
    return keep


def _is_colour_picture(picture):
    return picture is not None and picture.ndim == 3 and picture.shape[2] == 3 and picture.size > 0


def _sigmoid(values):
    return 1.0 / (1.0 + np.exp(-np.clip(values, -LOGIT_LIMIT, LOGIT_LIMIT)))
