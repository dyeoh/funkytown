"""What the game puts on the screen: the revive dialog, the max meso message, a rune, the client's error box."""

import ctypes
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_vision.assets.registry import AssetRegistry, Decode
from maple_vision.capture.client_dialog import ClientDialog, WindowsDesktop, find_client_dialog
from maple_vision.minimap.rune import SYMBOL, RuneFinder
from maple_vision.notices.dialogs import DISCONNECTED, GAME_MENU, LOGIN, REVIVE, Dialog, DialogFinder
from maple_vision.notices.meso_cap import (
    BANNER_RIGHT_X,
    HIT_SCORE,
    MESSAGE,
    WINDOW_S,
    BannerFinder,
    BannerMatch,
    MesoCapDetector,
)

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests" / "fixtures"
REGISTRY = AssetRegistry.from_dir(ROOT / "assets")
CLIENT = (768, 1366)
SAID = "The connection to the server has ended. \u8b66\u544a"


def scene() -> np.ndarray:
    return np.random.default_rng(0).integers(0, 120, (*CLIENT, 3), dtype=np.uint8)


def read(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    assert image is not None
    return image


# --- dialogs -----------------------------------------------------------------------------------


def shown(dialog: Dialog, at: tuple[int, int], scale: float = 1.0) -> np.ndarray:
    """A gray client with the dialog's picture on it."""
    frame = cv2.cvtColor(scene(), cv2.COLOR_BGR2GRAY)
    picture = REGISTRY.load(dialog.asset_id, decode=Decode.GRAY)
    frame[at[1] : at[1] + picture.shape[0], at[0] : at[0] + picture.shape[1]] = picture
    return cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)


def finder(dialog: Dialog) -> DialogFinder:
    return DialogFinder(dialog, REGISTRY.load(dialog.asset_id, decode=Decode.GRAY))


@pytest.mark.parametrize("dialog", [REVIVE, GAME_MENU, DISCONNECTED, LOGIN], ids=lambda dialog: dialog.asset_id)
def test_each_dialog_is_found_where_it_is_and_not_where_it_is_not(dialog: Dialog):
    look = finder(dialog)
    found = look.find(shown(dialog, (500, 330)))
    assert found is not None
    assert (found.box.left, found.box.top) == (500, 330)
    assert found.score > 0.99
    assert look.find(cv2.cvtColor(scene(), cv2.COLOR_BGR2GRAY)) is None
    assert look.find(np.zeros((8, 8), np.uint8)) is None


def test_the_revive_dialog_counts_in_the_middle_of_the_client_only():
    assert finder(REVIVE).find(shown(REVIVE, (20, 20))) is None
    assert finder(GAME_MENU).find(shown(GAME_MENU, (20, 20))) is not None


def test_a_client_of_another_size_has_the_picture_resized():
    found = finder(REVIVE).find(shown(REVIVE, (600, 380), 1.25), (1.25, 1.25))
    assert found is not None
    assert abs(found.x - 1.25 * (600 + 41)) <= 2


# --- the max meso message ----------------------------------------------------------------------


def client(name: str) -> np.ndarray:
    crop, frame = read(FIXTURES / "meso_cap" / name), np.zeros((*CLIENT, 3), np.uint8)
    frame[380 : 380 + crop.shape[0], 1066 : 1066 + crop.shape[1]] = crop
    return frame


def banner() -> BannerFinder:
    return BannerFinder(REGISTRY.load(MESSAGE, decode=Decode.COLOUR))


def test_the_message_is_found_on_live_frames_and_only_in_its_line():
    look = banner()
    for name in ("h2.jpg", "h28.jpg", "h36.jpg"):
        score, at = look.find(client(name))
        assert score >= HIT_SCORE
        assert at is not None
        assert abs(at[0] + look.size()[0] - BANNER_RIGHT_X) <= 4
    for name in ("h3.jpg", "h31.jpg", "h35.jpg"):
        assert look.find(client(name)).score < HIT_SCORE
    moved = np.zeros((*CLIENT, 3), np.uint8)
    moved[:, :-40] = client("h2.jpg")[:, 40:]
    assert look.find(moved) == BannerMatch(0.0, None)
    assert look.find(np.zeros((20, 20, 3), np.uint8)) == BannerMatch(0.0, None)


def test_the_message_is_sure_after_three_strong_hits_within_the_window_and_then_counts_afresh():
    strong, faded = BannerMatch(0.95, (1157, 604)), BannerMatch(0.71, (1157, 604))
    detector = MesoCapDetector()
    assert [detector.update(match, at) for at, match in enumerate((strong, faded, strong, strong, strong))] == [
        False,
        False,
        False,
        True,
        False,
    ]
    assert detector.hit_count == 1
    late = MesoCapDetector()
    assert not any(late.update(strong, number * (WINDOW_S / 2 + 0.1)) for number in range(9))


# --- a rune ------------------------------------------------------------------------------------


def test_a_rune_is_found_on_recorded_minimaps_and_none_where_there_is_none():
    look = RuneFinder(REGISTRY.load(SYMBOL, decode=Decode.COLOUR))
    symbol = REGISTRY.load("detection.minimap.rune")  # what the game draws
    shown_at = symbol[..., 3] > 0
    for path in sorted((FIXTURES / "minimap" / "pictures").glob("*.png")):
        picture = read(path)
        assert look.find(picture) is None, path.name
        picture[20:31, 40:51][shown_at] = symbol[..., :3][shown_at]
        hit = look.find(picture)
        assert hit is not None, path.name
        assert abs(hit.x - 45.5) <= 1.5
        assert abs(hit.y - 25.5) <= 1.5
    for odd in (np.zeros((0, 0, 3), np.uint8), np.zeros((40, 40), np.uint8), np.zeros((3, 3, 3), np.uint8)):
        assert look.find(odd) is None


# --- the client's error box --------------------------------------------------------------------


class MadeDesktop:
    """A client with a game window (100) and, when it is there, an error box (200) with a text and a button."""

    def __init__(self, windows: list[int], process: int | None = 4242) -> None:
        self.windows, self.process = windows, process

    def process_id(self, name: str) -> int | None:
        return self.process if name == "MapleStory.exe" else None

    def top_windows(self, process_id: int) -> list[int]:
        return self.windows

    def children(self, hwnd: int) -> list[int]:
        return [201, 202, 203] if hwnd == 200 else []

    def class_name(self, hwnd: int) -> str:
        names = {100: "MapleStoryClass", 200: "#32770", 201: "Static", 202: "Static", 203: "Button"}
        return names[hwnd]

    def text(self, hwnd: int) -> str:
        return {201: " The connection to the server has ended. ", 203: "OK"}.get(hwnd, "")


def test_the_clients_error_box_is_found_with_its_text():
    found = find_client_dialog(MadeDesktop([100, 200]))
    assert found == ClientDialog(200, "The connection to the server has ended.")
    assert find_client_dialog(MadeDesktop([100])) is None
    assert find_client_dialog(MadeDesktop([200], process=None)) is None


@pytest.fixture
def real_dialog() -> Iterator[tuple[int, int]]:
    """An error box as the client's, far outside the screen, that takes no focus: its handle and its text's."""
    user = ctypes.WinDLL("user32")
    user.CreateWindowExW.restype = ctypes.c_void_p
    user.CreateWindowExW.argtypes = [
        ctypes.c_ulong,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_ulong,
        *[ctypes.c_int] * 4,
        *[ctypes.c_void_p] * 4,
    ]
    user.DestroyWindow.argtypes = [ctypes.c_void_p]
    popup, child, visible, no_activate = 0x80000000, 0x40000000, 0x10000000, 0x08000080
    place = (-30000, -30000, 200, 100)
    hwnd = user.CreateWindowExW(no_activate, "#32770", "MapleStory", popup | visible, *place, None, None, None, None)
    assert hwnd
    try:
        text = user.CreateWindowExW(0, "Static", SAID, child | visible, 0, 0, 90, 20, hwnd, None, None, None)
        user.CreateWindowExW(0, "Button", "OK", child | visible, 0, 30, 90, 20, hwnd, None, None, None)
        yield hwnd, text
    finally:
        assert user.DestroyWindow(hwnd)


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows desktop")
def test_a_real_dialog_is_found_with_its_text(real_dialog: tuple[int, int]):
    class Own(WindowsDesktop):
        def process_id(self, name: str) -> int | None:
            return os.getpid()  # there may be several programs of this one's name

    hwnd, text = real_dialog
    desktop = Own()
    assert hwnd in desktop.top_windows(os.getpid())
    assert hwnd not in desktop.top_windows(4)  # the system's process has no windows
    assert desktop.children(hwnd)[0] == text
    assert (desktop.class_name(hwnd), desktop.class_name(text)) == ("#32770", "Static")
    assert find_client_dialog(desktop) == ClientDialog(hwnd, SAID)


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows desktop")
def test_a_real_process_is_found_by_its_name_in_any_case():
    desktop, own = WindowsDesktop(), Path(sys.executable).name
    assert desktop.process_id("no-such-program.exe") is None
    assert desktop.process_id(own) is not None
    assert desktop.process_id(own.upper()) == desktop.process_id(own.lower())


@pytest.mark.skipif(sys.platform == "win32", reason="any other system")
def test_there_is_no_desktop_elsewhere():
    with pytest.raises(OSError, match="Windows"):
        WindowsDesktop()
