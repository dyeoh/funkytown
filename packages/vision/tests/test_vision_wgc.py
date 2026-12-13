"""The WGC backend and window measurement (Windows only), with the capture library faked."""

from __future__ import annotations

import sys
import types
from typing import Any

import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_vision.capture.backend import ClientGeometry, RawImage, crop_client

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows Graphics Capture")

GEOMETRY = ClientGeometry(width=20, height=10, screen_left=108, screen_top=131, offset_x=8, offset_y=31)


class FakeLibraryCapture:
    """Stands in for ``windows_capture.WindowsCapture``: records its arguments and handlers."""

    instances: list[FakeLibraryCapture] = []

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.frame_handler: Any = None
        self.closed_handler: Any = None
        self.stopped = False
        FakeLibraryCapture.instances.append(self)

    def start_free_threaded(self) -> FakeLibraryCapture:
        return self

    def stop(self) -> None:
        self.stopped = True


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> type[FakeLibraryCapture]:
    FakeLibraryCapture.instances = []
    module = types.ModuleType("windows_capture")
    module.WindowsCapture = FakeLibraryCapture  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "windows_capture", module)
    return FakeLibraryCapture


@pytest.fixture
def game_window(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A window the test controls: its geometry, whether it exists, whether it is minimised."""
    from maple_vision.capture import window

    state: dict[str, Any] = {"geometry": GEOMETRY, "exists": True, "minimised": False, "hwnd": 4242}
    # as the real one: a minimised window has no client area to measure
    monkeypatch.setattr(window, "measure", lambda hwnd: None if state["minimised"] else state["geometry"])
    monkeypatch.setattr(window, "exists", lambda hwnd: state["exists"])
    monkeypatch.setattr(window, "is_minimised", lambda hwnd: state["minimised"])
    monkeypatch.setattr(window, "find_game_window", lambda title="MapleStory": state["hwnd"])
    return state


def _window_image() -> np.ndarray:
    image = np.zeros((50, 40, 4), dtype=np.uint8)  # title bar and borders around a 20x10 client area
    image[31:41, 8:28] = (10, 20, 30, 255)
    return image


def _library_frame(image: np.ndarray, timespan: int) -> Any:
    return types.SimpleNamespace(frame_buffer=image, timespan=timespan)


def test_the_client_area_is_cut_out_as_a_copy_and_a_window_image_too_small_is_skipped():
    image = _window_image()
    client = crop_client(image, GEOMETRY)
    assert client is not None
    assert client.shape == (10, 20, 4)
    assert client[0, 0].tolist() == [10, 20, 30, 255]
    client[0, 0] = 0
    assert image[31, 8].tolist() == [10, 20, 30, 255]  # a copy: the library's buffer is untouched

    assert crop_client(image[:35], GEOMETRY) is None  # mid-resize: the client area does not fit
    assert crop_client(image, ClientGeometry(width=0, height=0)) is None


@windows_only
@pytest.mark.usefixtures("game_window")
def test_the_callback_hands_over_the_client_area_with_the_images_own_capture_time(library: type[FakeLibraryCapture]):
    from maple_vision.capture.wgc import WgcWindowBackend

    clock = FakeClock(200.0)
    backend = WgcWindowBackend(4242, clock)
    received: list[RawImage] = []
    backend.start(received.append)
    session = library.instances[0]
    assert session.kwargs == {"cursor_capture": False, "draw_border": False, "window_hwnd": 4242}

    session.frame_handler(_library_frame(_window_image(), timespan=123_456_789_0), None)
    assert len(received) == 1
    assert received[0].pixels.shape == (10, 20, 4)
    assert received[0].captured_at == pytest.approx(123.4567890)

    # stamped with a display time still ahead of us: it cannot have been captured after it arrived
    session.frame_handler(_library_frame(_window_image(), timespan=200_014_000_0), None)
    assert received[1].captured_at == 200.0

    session.frame_handler(_library_frame(_window_image()[:35], timespan=0), None)  # mid-resize
    assert len(received) == 2  # nothing handed over for an image the client area does not fit in


@windows_only
def test_a_resized_window_is_measured_again_before_its_first_image_is_cut(
    library: type[FakeLibraryCapture], game_window: dict[str, Any]
):
    from maple_vision.capture.wgc import WgcWindowBackend

    backend = WgcWindowBackend(4242)
    received: list[RawImage] = []
    backend.start(received.append)
    session = library.instances[0]
    session.frame_handler(_library_frame(_window_image(), 0), None)
    assert received[-1].pixels.shape == (10, 20, 4)

    # the window grew; the next poll is still to come, but the image itself shows it
    bigger = np.zeros((70, 60, 4), dtype=np.uint8)
    bigger[31:61, 8:48] = (1, 2, 3, 255)
    game_window["geometry"] = ClientGeometry(width=40, height=30, offset_x=8, offset_y=31)
    session.frame_handler(_library_frame(bigger, 0), None)
    assert received[-1].pixels.shape == (30, 40, 4)
    assert received[-1].pixels[0, 0].tolist() == [1, 2, 3, 255]


@windows_only
def test_polling_follows_the_window_moved_minimised_and_gone(
    library: type[FakeLibraryCapture], game_window: dict[str, Any]
):
    from maple_vision.capture.wgc import WgcWindowBackend

    backend = WgcWindowBackend(4242)
    received: list[RawImage] = []
    backend.start(received.append)
    assert backend.poll().geometry == GEOMETRY

    game_window["minimised"] = True
    state = backend.poll()
    assert (state.geometry, state.delivering, state.closed) == (None, False, False)
    library.instances[0].frame_handler(_library_frame(_window_image(), 0), None)
    assert received == []  # no client area to cut out while minimised

    game_window["minimised"] = False
    game_window["geometry"] = ClientGeometry(width=20, height=10, offset_x=0, offset_y=0)
    assert backend.poll().geometry.offset_x == 0  # type: ignore[union-attr]

    game_window["exists"] = False
    assert backend.poll().closed


@windows_only
@pytest.mark.usefixtures("game_window")
def test_a_session_the_library_closed_is_reported_and_stopping_twice_is_harmless(library: type[FakeLibraryCapture]):
    from maple_vision.capture.wgc import WgcWindowBackend

    backend = WgcWindowBackend(4242)
    backend.start(lambda raw: None)
    library.instances[0].closed_handler()
    assert backend.poll().closed

    backend.stop()
    backend.stop()
    assert library.instances[0].stopped


@windows_only
@pytest.mark.usefixtures("library")
def test_opening_the_game_window_gives_a_backend_or_nothing(game_window: dict[str, Any]):
    from maple_vision.capture.wgc import open_game_window

    backend = open_game_window()
    assert backend is not None
    assert backend.name == "wgc"

    game_window["hwnd"] = None
    assert open_game_window() is None


@windows_only
def test_a_real_window_is_found_and_measured_in_client_pixels():
    import tkinter as tk

    from maple_vision.capture import window

    root = tk.Tk()
    try:
        root.title("maple-vision-window-test")
        root.geometry("320x200+60+60")
        root.update()
        hwnd = window.find_game_window("maple-vision-window-test")
        assert hwnd is not None
        assert window.exists(hwnd)
        assert not window.is_minimised(hwnd)

        geometry = window.measure(hwnd)
        assert geometry is not None
        assert (geometry.width, geometry.height) == (320, 200)
        assert geometry.offset_y > geometry.offset_x >= 0  # a title bar above, a thin border beside
        assert window.find_game_window("no such window anywhere") is None
    finally:
        root.destroy()
    assert not window.exists(hwnd)
    assert window.measure(hwnd) is None
