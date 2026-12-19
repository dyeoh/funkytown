# ruff: noqa: E402, E501 (verbatim legacy lines, two modules in one file)
"""Frozen copy of the legacy rune solver, for parity tests only.

Copied verbatim from ``legacy-baseline`` (main @ 1d3b7a9b; unchanged up to develop @ 86c8bcd1):
``src/detection/rune_model.py`` (the network, its decoding and the file checks), then
``src/modules/rune_solver.py`` (the choice between the API and the local model). The legacy
copies were deleted when the legacy bot adopted ``maple_solver`` (ADR-0009); this file keeps
what they did, so ``test_rune_parity.py`` can go on comparing the new code with it. Do not
edit it and do not import it outside ``tests/parity`` and ``tests/live``.

Verbatim, except the lines marked ``# reference:``. The solver part imported the bot's
config, its settings and the model module; here those are stand-ins the test replaces.
``MODEL_DIR`` is kept as it was written: from ``tests/parity`` it resolves to the same
``assets/detection/rune`` folder as it did from ``src/detection``.
"""

# --- src/detection/rune_model.py ------------------------------------------------------------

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


# --- src/modules/rune_solver.py -------------------------------------------------------------

"""
Rune solver module providing two solver backends:
- API solver: sends the rune crop to the external rune solver service
- Local solver: the service's YOLO network run inside the bot
  (src/detection/rune_model.py)

The active solver is selected via GUI config (Automation > Rune Solver Mode).
Each backs the other up: API mode falls back to the local model when the
service gives fewer than four arrows, and local mode uses the API when the
bot has no model file.
"""

import base64
import json
import threading
from types import SimpleNamespace  # reference: for the stand-ins below

import cv2
import requests

config = SimpleNamespace(gui=None, capture=None)  # reference: was `from src.common import config`; the test sets gui and capture
local_settings = SimpleNamespace(get_rune_solver_url=lambda: 'http://127.0.0.1:8001')  # reference: was `from src.common.local_settings import local_settings`; the test sets the address
# reference: `from src.detection.rune_model import RuneModel` dropped: RuneModel is defined above

ARROWS_WANTED = 4
API_TIMEOUT_S = (3.0, 10.0)     # to connect, to answer: a service that is not there fails fast

_model = None
_model_lock = threading.Lock()


def solve_rune():
    """
    Dispatch to the configured rune solver backend.

    Reads 'Rune Solver Mode' from automation settings:
    - 'api': sends the crop to the external solver API (falls back to the local model)
    - 'local': the local model (the API when there is no model)

    Returns:
        list[str]: Arrow directions (e.g. ['up', 'down', 'left', 'right']),
                   or empty list on failure.
    """
    if _get_solver_mode() == 'local':
        return _solve_local()

    # API mode with automatic local fallback
    result = _solve_api()
    if len(result) >= ARROWS_WANTED:
        return result

    print("[Rune] API returned insufficient results, falling back to the local model")
    # A fresh crop for the model. What the API did find is kept when the model
    # finds nothing, so the caller still sees that a rune is on screen.
    return _solve_model() or result


def preload():
    """Load the local model in the background, so the first rune does not wait for it."""
    thread = threading.Thread(target=local_model, name='rune-model-load', daemon=True)
    thread.start()
    return thread


def local_model():
    """The local model, loaded on first use (once; a failed load is not retried)."""
    global _model
    with _model_lock:
        if _model is None:
            _model = RuneModel()
        return _model


def _get_solver_mode():
    """Read rune solver mode from GUI settings, defaulting to 'api'."""
    try:
        return config.gui.settings.auto.auto_change_settings.get('Rune Solver Mode')
    except (AttributeError, KeyError):
        return 'api'


# Rune region coordinates relative to the game window (1366x768 resolution)
_RUNE_Y1 = 143
_RUNE_Y2 = 371
_RUNE_X1 = 381
_RUNE_X2 = 957


def _capture_rune_region():
    """
    Crop the rune puzzle region from the existing capture frame.

    Uses config.capture.frame instead of a separate PIL ImageGrab call,
    eliminating a redundant GDI BitBlt (~3-6ms) and the PIL dependency.

    Returns:
        numpy.ndarray or None: BGR rune region, or None on failure.
    """
    try:
        frame = config.capture.frame
        if frame is None:
            print("[Rune] No capture frame available")
            return None
        return frame[_RUNE_Y1:_RUNE_Y2, _RUNE_X1:_RUNE_X2].copy()
    except Exception as e:
        print(f"[Rune] Failed to capture rune region: {e}")
        return None


# ---------------------------------------------------------------------------
# API solver
# ---------------------------------------------------------------------------

def _solve_api():
    """
    Capture a screenshot and send it to the external rune solver API.

    Sends the image as base64-encoded PNG for compact payloads (~50-100x
    smaller than raw array format) and improved latency (~2s faster).

    Returns:
        list[str]: Arrow directions, or empty list on failure.
    """
    screenshot = _capture_rune_region()
    if screenshot is None:
        return []

    # Encode as base64 PNG for efficient transmission
    try:
        # Convert BGR frame to RGB for API compatibility
        img = cv2.cvtColor(screenshot, cv2.COLOR_BGR2RGB)

        # Encode to PNG and then base64
        success, png_buffer = cv2.imencode('.png', img)
        if not success:
            print("[Rune] Failed to encode image to PNG")
            return []

        base64_image = base64.b64encode(png_buffer).decode('utf-8')
        payload = {'image': base64_image}
    except Exception as e:
        print(f"[Rune] Failed to prepare payload: {e}")
        return []

    # Send request
    r = None
    try:
        link = local_settings.get_rune_solver_url() + '/predict'
        r = requests.post(url=link, json=payload, timeout=API_TIMEOUT_S)
        r.raise_for_status()
    except requests.exceptions.Timeout:
        print("[Rune] Request to rune solver timed out")
        return []
    except requests.exceptions.ConnectionError:
        print("[Rune] Failed to connect to rune solver API")
        return []
    except requests.exceptions.HTTPError as e:
        print(f"[Rune] HTTP error from rune solver API: {e}")
        return []
    except Exception as e:
        print(f"[Rune] Request to rune solver failed: {e}")
        return []

    # Parse response
    try:
        json_data = json.loads(r.text)
        if 'prediction' not in json_data:
            print("[Rune] Invalid response format from rune solver")
            return []

        sms = json_data['prediction']
        print(json_data['prediction'])

        if not sms:
            print("[Rune] Empty prediction received")
            return []
    except json.JSONDecodeError as e:
        print(f"[Rune] Failed to parse JSON response: {e}")
        return []
    except Exception as e:
        print(f"[Rune] Failed to process API response: {e}")
        return []
    finally:
        if r is not None:
            r.close()
            del r

    direction_map = {'u': 'up', 'd': 'down', 'l': 'left', 'r': 'right'}
    return [direction_map[c] for c in sms if c in direction_map]


# ---------------------------------------------------------------------------
# Local solver: the YOLO network inside the bot
# ---------------------------------------------------------------------------

def _solve_local():
    """
    Local mode: the model, or the API when the bot has no model.

    Returns:
        list[str]: Arrow directions left to right, or empty list on failure.
    """
    model = local_model()
    if model.available:
        return _solve_model()
    print(f"[Rune] No local model ({model.problem}), using the API")
    return _solve_api()


def _solve_model():
    """
    Read the rune crop with the local model.

    Returns:
        list[str]: Arrow directions left to right, or empty list on failure.
    """
    model = local_model()
    if not model.available:
        print(f"[Rune] No local model ({model.problem})")
        return []
    crop = _capture_rune_region()
    if crop is None:
        return []
    try:
        directions = model.read(crop)
    except cv2.error as e:
        print(f"[Rune] Local model failed: {e}")
        return []
    print(f"[Rune] Local model found {len(directions)} arrows: {directions}")
    return directions
