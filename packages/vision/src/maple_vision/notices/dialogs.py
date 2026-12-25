"""Dialogs and screens the game shows, each found by one picture of it.

A ``Dialog`` says which picture, how well it must match and where to look; ``DialogFinder``
looks. The thresholds and places are the legacy bot's (``src/modules/notifier.py``,
``src/game/login_popups.py``, ``src/login/login_screen.py``), and the answers are held to it by
``tests/parity/test_watchers_parity.py``. The pictures come from the asset registry, decoded in
gray by its reader (``Decode.GRAY``).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..frames import Image
from ..matching.region import crop
from ..matching.scale import REFERENCE_SCALE, Scale, TemplateScaler
from ..matching.search import Hit, find_all, fits
from ..minimap.box import Box

QUARTERS = 4


@dataclass(frozen=True, slots=True)
class Dialog:
    """One dialog or screen: its picture in the asset registry and what counts as a match."""

    asset_id: str
    threshold: float
    centre_only: bool = False  # looked for in the middle half of the client only, on both axes


REVIVE = Dialog("ui.dialog.revive", 0.75, centre_only=True)  # the dead character's dialog
GAME_MENU = Dialog("ui.menu.character_header", 0.85)  # the game MENU, by its "Character" column
DISCONNECTED = Dialog("ui.login.disconnected_dialog", 0.80)  # on the login screen, after the server let go
LOGIN = Dialog("ui.login.login_button", 0.80)  # the login screen, by its button


@dataclass(frozen=True, slots=True)
class Found:
    """Where a dialog's picture was found, in client-area pixels."""

    score: float
    x: float  # the centre, between pixels
    y: float
    box: Box  # the picture's rectangle, on whole pixels


def middle(height: int, width: int) -> Box:
    """The middle half of an image on both axes."""
    return Box(
        left=width // QUARTERS,
        top=height // QUARTERS,
        right=3 * width // QUARTERS,
        bottom=3 * height // QUARTERS,
    )


class DialogFinder:
    """Looks for one dialog. ``template``: its picture in gray, cut at the reference client."""

    def __init__(self, dialog: Dialog, template: Image) -> None:
        self._dialog = dialog
        self._template = template
        self._scaler = TemplateScaler()

    def find(self, gray: Image, scale: Scale = REFERENCE_SCALE) -> Found | None:
        """The best match in ``gray`` (a whole frame in gray), or None. ``scale``: the client over the reference."""
        left, top, area = 0, 0, gray
        if self._dialog.centre_only:
            box = middle(gray.shape[0], gray.shape[1])
            left, top, area = box.left, box.top, crop(gray, box)
        template = self._scaler.scaled(self._template, scale)
        if area.size == 0 or not fits(template, area):
            return None
        hits = find_all(area, template, self._dialog.threshold)
        return _found(hits[0], template, left, top) if hits else None


def _found(hit: Hit, template: Image, left: int, top: int) -> Found:
    height, width = template.shape[:2]
    x, y = hit.x + left, hit.y + top
    corner = (max(0, round(x) - width // 2), max(0, round(y) - height // 2))
    return Found(hit.score, x, y, Box(corner[0], corner[1], corner[0] + width, corner[1] + height))
