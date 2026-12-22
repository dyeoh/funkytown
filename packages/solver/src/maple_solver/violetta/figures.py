"""The figures in a frame of the Violetta window, by a small network on the CPU (OpenCV's DNN module).

The network sees frames t-2, t-1 and t and gives a heatmap of figure centres with their size,
so the walking translucent figures stand out from the colour-flipping cones. It was trained in
the research repository (lie_detector/violetta_msea_net3.py): net3 is net2 retrained on
labelled real shuffle frames and on a simulator that follows the real choreography; in the
real rounds it finds four figures in 93% of the shuffle frames (net2: 48%).

The file is the model manifest's ``VIOLETTA_MODEL_ID`` (``assets/models.toml``):
``load_figure_net`` checks it before OpenCV gets it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

import cv2
import numpy as np
from numpy.typing import NDArray

from ..loading import describe
from ..manifest import ModelEntry, ModelError, ModelFault, check_file
from .stage import Figure
from .window import Picture

VIOLETTA_MODEL_ID = "violetta_figures"  # the network's entry in the model manifest
NET_STACK = 3  # frames the network sees at once
NET_STRIP_Y = (62, 262)  # the window's rows it sees
NET_WIDTH = 440  # and columns, from the left
NET_SCALE = 0.5
NET_CELL_PX = 4  # window px per cell of the heatmap
PIXEL_MAX = 255.0
PEAK_MIN = 0.2
PEAK_NMS = 5  # cells
MAX_FIGURES = 6
STACK_GAP_S = 0.15  # frames further apart than this do not share the 3-frame input (trained at ~19 fps)


class FigureNet(Protocol):
    """What the finder needs of the network: OpenCV's ``cv2.dnn.Net``, or a stand-in in tests."""

    def setInput(self, blob: NDArray[np.float32], /) -> None:  # noqa: N802 (OpenCV's name)
        """Set the input of the next ``forward``."""
        ...

    def forward(self) -> NDArray[Any]:
        """The output for the input set last: 1 x 4 x rows x columns."""
        ...


class FigureFinder:
    """Figures (x, y, scale, score) in window px from the last ``NET_STACK`` window crops.

    Feed every crop in time order. Not safe to call from several threads.
    """

    def __init__(self, net: FigureNet) -> None:
        self.net = net
        self._recent: list[Picture] = []
        self._last_t: float | None = None

    def figures(self, window: Picture, t: float | None = None) -> list[Figure]:
        """Figures in this crop; ``t`` (s) restarts the frame stack after a capture gap."""
        if t is not None and self._last_t is not None and abs(t - self._last_t) > STACK_GAP_S:
            self._recent = []  # do not mix frames across a stall
        self._last_t = t
        y0, y1 = NET_STRIP_Y
        strip = cv2.resize(window[y0:y1, :NET_WIDTH], None, fx=NET_SCALE, fy=NET_SCALE, interpolation=cv2.INTER_AREA)
        self._recent = [*self._recent, strip.transpose(2, 0, 1)][-NET_STACK:]
        stack = [self._recent[0]] * (NET_STACK - len(self._recent)) + self._recent
        blob = np.ascontiguousarray(np.concatenate(stack), np.float32)[None] / PIXEL_MAX
        self.net.setInput(blob)
        return decode(self.net.forward()[0])


def decode(maps: NDArray[Any], min_p: float = PEAK_MIN) -> list[Figure]:
    """(4, rows, columns) network output -> figures in window px, strongest first."""
    prob = 1.0 / (1.0 + np.exp(-maps[0]))
    peak = (prob == cv2.dilate(prob, np.ones((PEAK_NMS, PEAK_NMS), np.uint8))) & (prob >= min_p)
    ys, xs = np.nonzero(peak)
    out: list[Figure] = []
    for i in np.argsort(-prob[ys, xs])[:MAX_FIGURES]:
        y, x = ys[i], xs[i]
        centre_x = (x + 0.5 + maps[1, y, x]) * NET_CELL_PX
        centre_y = (y + 0.5 + maps[2, y, x]) * NET_CELL_PX + NET_STRIP_Y[0]
        out.append((float(centre_x), float(centre_y), float(np.exp(maps[3, y, x])), float(prob[y, x])))
    return out


def load_figure_net(entry: ModelEntry, *, read_net: Callable[[str], FigureNet] | None = None) -> FigureNet:
    """The network of ``entry``, once its file has passed the manifest's checks.

    Raises ``ModelError``: ``MISSING``, ``LFS_POINTER`` or ``WRONG_FILE`` from the checks,
    ``UNREADABLE`` for a file OpenCV cannot read. ``read_net`` stands in for OpenCV in tests.
    """
    check_file(entry)
    try:
        return (read_net or _read_onnx)(str(entry.file))
    except cv2.error as error:
        raise ModelError(ModelFault.UNREADABLE, describe(error)) from error


def _read_onnx(path: str) -> FigureNet:
    return cv2.dnn.readNetFromONNX(path)
