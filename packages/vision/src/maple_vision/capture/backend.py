"""What a capture backend is, and a fake one for tests (ADR-0004).

A backend delivers images of the game's client area, as it gets them, to a
sink. It does no conversion and makes no decisions: the capture service does
that, the same way for every backend.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from ..frames import Image


@dataclass(frozen=True, slots=True, eq=False)
class RawImage:
    """One image as a backend delivers it: client area, BGRA, with its capture time."""

    pixels: Image  # height x width x 4, BGRA; owned by the receiver
    captured_at: float


@dataclass(frozen=True, slots=True)
class ClientGeometry:
    """Where the game's client area is, measured at one moment.

    ``screen_left``/``screen_top`` place it on the screen (for the input
    backend). ``offset_x``/``offset_y`` place it inside the captured window
    image, which includes the title bar and borders.
    """

    width: int
    height: int
    screen_left: int = 0
    screen_top: int = 0
    offset_x: int = 0
    offset_y: int = 0


@dataclass(frozen=True, slots=True)
class BackendState:
    """What a backend reports when polled."""

    geometry: ClientGeometry | None  # None while the client area cannot be measured (minimised, gone)
    closed: bool = False  # the source is gone for good: this backend must be replaced
    delivering: bool = True  # images are expected now (false while the window is minimised)


Sink = Callable[[RawImage], None]


def crop_client(window_image: Image, geometry: ClientGeometry) -> Image | None:
    """A copy of the client area cut out of ``window_image``, or None if it does not fit.

    The window image includes the title bar and borders. It does not fit
    while the window is being resized or moved: the caller waits for the
    next image. The copy is the one full-frame allocation of the capture path.
    """
    x, y, width, height = geometry.offset_x, geometry.offset_y, geometry.width, geometry.height
    if width <= 0 or height <= 0 or window_image.shape[0] < y + height or window_image.shape[1] < x + width:
        return None
    return window_image[y : y + height, x : x + width].copy()


class CaptureBackend(Protocol):
    """A source of client-area images."""

    @property
    def name(self) -> str:
        """Short name for logs and status (``wgc``, ``replay``, ``fake``)."""
        ...

    def start(self, sink: Sink) -> None:
        """Begin delivering images to ``sink`` (called from the backend's own thread)."""
        ...

    def poll(self) -> BackendState:
        """Re-measure and report the source's state. Cheap; called several times a second."""
        ...

    def stop(self) -> None:
        """Stop delivering and release the source. Safe to call twice."""
        ...


class FakeBackend:
    """A backend a test drives by hand: ``emit`` an image, ``close`` the source."""

    name = "fake"

    def __init__(self, geometry: ClientGeometry | None = None) -> None:
        self.geometry = geometry
        self.closed = False
        self.delivering = True
        self.started = False
        self.stopped = False
        self._sink: Sink | None = None

    def start(self, sink: Sink) -> None:
        """Remember the sink."""
        self._sink = sink
        self.started = True

    def emit(self, pixels: Image, captured_at: float) -> None:
        """Deliver one image to the sink, as a real backend's callback would."""
        if self._sink is not None and not self.stopped:
            self._sink(RawImage(pixels, captured_at))

    def poll(self) -> BackendState:
        """The state the test set."""
        return BackendState(self.geometry, closed=self.closed, delivering=self.delivering)

    def stop(self) -> None:
        """Stop delivering."""
        self.stopped = True
