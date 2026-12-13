"""Windows Graphics Capture of the game window (ADR-0004).

WGC delivers an image whenever the desktop compositor draws the window. The
callback runs on the capture library's thread and the buffer is valid only
while it runs, so it does the least possible: cut out the client area (the
one copy) and pass it on.

Capture times come from the image itself (``timespan``, the same clock as
``time.perf_counter``). That stamp is when the compositor planned to show the
image, which on a fast machine is a few milliseconds after it reaches us
(measured 2026-12-14: 14 ms ahead on a desktop PC, behind on the GPU-PV VMs).
An image cannot have been captured after it arrived, so the capture time is
never later than the arrival.
"""

from __future__ import annotations

import sys
from typing import Any

from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, Clock

from ..frames import as_image
from . import window
from .backend import BackendState, CaptureBackend, ClientGeometry, RawImage, Sink, crop_client

log = get_logger(__name__)

WGC_NAME = "wgc"
TIMESPAN_TICKS_PER_S = 10_000_000  # 100 ns units


def _new_session(hwnd: int) -> Any:
    """The capture library's session for ``hwnd`` (Windows only).

    The library is imported here, not at the top of the module: it exists on
    Windows only, and the package must import anywhere.
    """
    if sys.platform != "win32":
        raise OSError(window.NOT_WINDOWS)
    from windows_capture import WindowsCapture

    return WindowsCapture(cursor_capture=False, draw_border=False, window_hwnd=hwnd)


class WgcWindowBackend:
    """Captures one window, cropped to its client area."""

    name = WGC_NAME

    def __init__(self, hwnd: int, clock: Clock = SYSTEM_CLOCK) -> None:
        capture = _new_session(hwnd)
        self._hwnd = hwnd
        self._clock = clock
        self._geometry: ClientGeometry | None = window.measure(hwnd)
        self._sink: Sink | None = None
        self._image_size: tuple[int, int] | None = None  # of the last window image seen
        self._closed = False
        self._control: Any = None
        capture.frame_handler = self._on_frame_arrived
        capture.closed_handler = self._on_closed
        self._capture = capture

    def _on_frame_arrived(self, frame: Any, _control: Any) -> None:
        """The capture library's callback: crop, copy, hand over."""
        window_image = as_image(frame.frame_buffer)
        size = (window_image.shape[1], window_image.shape[0])
        if size != self._image_size:
            # the window was resized: its client area is elsewhere now, and the next poll is up to 100 ms away
            self._image_size = size
            self._geometry = window.measure(self._hwnd)
        sink, geometry = self._sink, self._geometry
        if sink is None or geometry is None:
            return
        client = crop_client(window_image, geometry)
        if client is not None:
            sink(RawImage(client, min(frame.timespan / TIMESPAN_TICKS_PER_S, self._clock.now())))

    def _on_closed(self) -> None:
        self._closed = True

    def start(self, sink: Sink) -> None:
        """Begin capturing on the library's own thread."""
        self._sink = sink
        if self._control is None:
            self._control = self._capture.start_free_threaded()

    def poll(self) -> BackendState:
        """Re-measure the window; closed once the window or the session is gone."""
        if self._closed or not window.exists(self._hwnd):
            self._geometry = None
            return BackendState(None, closed=True, delivering=False)
        minimised = window.is_minimised(self._hwnd)
        self._geometry = None if minimised else window.measure(self._hwnd)
        return BackendState(self._geometry, delivering=self._geometry is not None)

    def stop(self) -> None:
        """End the capture session."""
        control, self._control = self._control, None
        self._sink = None
        if control is None:
            return
        try:
            control.stop()
        except Exception:
            log.exception("capture.session_stop_failed", backend=WGC_NAME)


def open_game_window(title: str = window.GAME_TITLE) -> CaptureBackend | None:
    """A backend for the game window titled ``title``, or None while there is no such window."""
    hwnd = window.find_game_window(title)
    if hwnd is None:
        return None
    return WgcWindowBackend(hwnd)
