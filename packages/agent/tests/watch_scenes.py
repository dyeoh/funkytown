"""Made screens for the watchers: the rig's client with what they look for drawn on it."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from agent_rig import MINIMAP, screen
from maple_agent.folders import installation
from maple_agent.watch import View
from maple_vision.assets.registry import AssetRegistry, Decode
from maple_vision.frames import Image
from maple_vision.minimap.box import Box

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"
RUNE_AT = (180, 30)  # the symbol's top-left on the minimap's picture
PANEL_AT = (560, 250)  # the panel's top-left in the client
PANEL_IN_PICTURE = (23, 20)  # and in the recorded picture
MINIMAP_BOX = Box(MINIMAP[0], MINIMAP[1], 249, 145)


def asset(name: str, decode: Decode = Decode.AS_STORED) -> Image:
    return AssetRegistry.from_dir(installation() / "assets").load(name, decode=decode)


def fixture(name: str) -> Image:
    image = cv2.imread(str(FIXTURES / name), cv2.IMREAD_COLOR)
    assert image is not None, name
    return image  # type: ignore[return-value]


def put(image: Image, picture: Image, at: tuple[int, int]) -> Image:
    """``picture`` drawn on ``image`` in place, where it is not transparent. Returns ``image``."""
    height, width = picture.shape[:2]
    area = image[at[1] : at[1] + height, at[0] : at[0] + width]
    shown = picture[..., 3] > 0 if picture.shape[2] == 4 else np.ones((height, width), bool)
    area[shown] = picture[..., :3][shown]
    return image


def with_rune(image: Image | None = None) -> Image:
    at = (MINIMAP[0] + RUNE_AT[0], MINIMAP[1] + RUNE_AT[1])
    return put(screen() if image is None else image, asset("detection.minimap.rune"), at)


def with_panel(image: Image | None = None) -> Image:
    at = (PANEL_AT[0] - PANEL_IN_PICTURE[0], PANEL_AT[1] - PANEL_IN_PICTURE[1])
    return put(screen() if image is None else image, fixture("lie_detector/panel_58s.jpg"), at)


def with_dialog(name: str, at: tuple[int, int] = (600, 330)) -> Image:
    return put(screen(), asset(name, Decode.COLOUR), at)


def with_message(number: int = 2) -> Image:
    """The recorded band of the red message, where it was."""
    return put(screen(), fixture(f"meso_cap/h{number}.jpg"), (1066, 380))


def jail() -> Image:
    return put(np.full((768, 1366, 3), 8, np.uint8), fixture("lie_detector/room_of_truth.jpg"), (380, 80))


def with_title(family: str, at: tuple[int, int] = (500, 100)) -> Image:
    return put(screen(), asset(f"detection.lie_detector.title_{family}"), at)


def view(image: Image, seq: int, now: float, at: object, *, has_player: bool = True, session: int = 1) -> View:
    """A view of ``image`` as the watcher thread makes one."""
    image.setflags(write=False)
    picture = MINIMAP_BOX.crop(image)
    return View(seq, session, image, picture, MINIMAP_BOX, has_player, now, at)  # type: ignore[arg-type]
