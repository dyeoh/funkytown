"""One look of each watcher: a ``View`` in, a ``Sight`` or None out.

What is seen and when it counts is the libraries' (``maple_solver``, ``maple_vision``), ported from
the legacy notifier with its thresholds. Here it is only asked, and its answer put in one form.
Each object belongs to the watcher thread.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Protocol

from maple_solver.entry_notice.detector import NoticeDetector
from maple_solver.entry_notice.matching import NoticeMatcher, Sighting
from maple_solver.entry_notice.text import Weights, text_score
from maple_solver.lie_detector.minigames import Minigame, MinigameDetector, TitleFinder, window_box
from maple_solver.lie_detector.panel import PANEL_H, PANEL_W, PanelDetector, PanelFinder
from maple_solver.lie_detector.room_of_truth import LABEL_AT, RoomOfTruthDetector
from maple_vision.assets.registry import Decode
from maple_vision.capture.client_dialog import Desktop, find_client_dialog
from maple_vision.minimap.rune import SYMBOL, RuneFinder
from maple_vision.minimap.tracker import NO_FRAME
from maple_vision.notices.dialogs import DISCONNECTED, GAME_MENU, LOGIN, REVIVE, Dialog, DialogFinder, Found
from maple_vision.notices.meso_cap import MESSAGE, BannerFinder, MesoCapDetector

from .kit import Kit
from .sights import Sight, What, client_box
from .views import View

NOTICE_TEXT = "detection.lie_detector.starburst_text_edges"
TITLES = MappingProxyType(
    {
        Minigame.VIOLETTA: "detection.lie_detector.title_violetta",
        Minigame.FIGURE: "detection.lie_detector.title_figure",
    }
)
JAIL_LABEL = "detection.lie_detector.room_of_truth_label"
RUNE_PX = 11  # the symbol's side in the game's own sprite
SCREEN_CHECKS = 2  # looks in a row that must see the login screen or its dialog


class Look(Protocol):
    """What a watcher does in its turn."""

    def look(self, view: View) -> Sight | None:
        """What it sees now, on every look for as long as it sees it; None for nothing."""
        ...


def _dialog_finder(kit: Kit, dialog: Dialog) -> DialogFinder:
    return DialogFinder(dialog, kit.picture(dialog.asset_id, Decode.GRAY))


def _sight_of(what: What, found: Found) -> Sight:
    box = found.box
    return Sight(what, found.score, client_box(box.left, box.top, box.width, box.height))


class RuneLook:
    """A rune's symbol on the minimap."""

    def __init__(self, kit: Kit) -> None:
        self._finder = RuneFinder(kit.picture(SYMBOL, Decode.COLOUR))

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        if view.minimap is None or view.minimap_box is None:
            return None
        hit = self._finder.find(view.minimap, view.scale)
        if hit is None:
            return None
        width, height = RUNE_PX * view.scale[0], RUNE_PX * view.scale[1]
        left = view.minimap_box.left + hit.x - width / 2
        top = view.minimap_box.top + hit.y - height / 2
        return Sight(What.RUNE, hit.score, client_box(left, top, width, height))


class EntryNoticeLook:
    """The moving "Click N times" notice, before the Lie Detector itself.

    The game MENU has rows of text at the notice's line pitch and passes for it; its header tells
    the two apart, as in legacy. What the text check makes of the notice is only recorded.
    """

    def __init__(self, kit: Kit) -> None:
        self._detector = NoticeDetector(NoticeMatcher(kit.picture(NOTICE_TEXT, Decode.GRAY)), kit.clock)
        self._menu = _dialog_finder(kit, GAME_MENU)
        self._weights: Weights = kit.text_weights()
        self._showing = False
        self._text_score: float | None = None

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        found = self._detector.last if self._detector.update(view.image) else None
        if found is None:
            self._showing = False
            return None
        if not self._showing and not self._begins(view, found):
            return None
        x, y, width, height = found.box
        box = client_box(x, y, width, height)
        return Sight(What.CLICKER, found.score, box, tilt_deg=found.angle, text_score=self._text_score)

    def _begins(self, view: View, found: Sighting) -> bool:
        """The two checks that are made once: False when it is the MENU, and then all is forgotten."""
        if self._menu.find(view.gray, view.scale) is not None:
            self._detector.reset()
            return False
        self._showing = True
        self._text_score = text_score(self._weights, view.image, found)
        return True


class TextPanelLook:
    """The Lie Detector's text captcha."""

    def __init__(self, _kit: Kit) -> None:
        self._detector = PanelDetector(PanelFinder())

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        self._detector.update(view.image)
        at = self._detector.last_at
        if not self._detector.showing or at is None:
            return None
        return Sight(What.CAPTCHA, float(self._detector.last_score), client_box(at[0], at[1], PANEL_W, PANEL_H))


class MinigamesLook:
    """The figure and the Violetta minigame, by their windows' titles."""

    def __init__(self, kit: Kit) -> None:
        self._detector = MinigameDetector(TitleFinder({family: kit.picture(name) for family, name in TITLES.items()}))

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        self._detector.update(view.image)
        score, family, at = self._detector.last
        if not self._detector.showing or family is None or at is None:
            return None
        return Sight(What(family.value), score, client_box(*window_box(family, at, view.image)))


class RoomOfTruthLook:
    """The jail a failed or missed Lie Detector leads to."""

    def __init__(self, kit: Kit) -> None:
        label = kit.picture(JAIL_LABEL, Decode.COLOUR)
        self._detector = RoomOfTruthDetector(label)
        self._box = client_box(*LABEL_AT, label.shape[1], label.shape[0])

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        self._detector.update(view.image)
        return Sight(What.ROOM_OF_TRUTH, self._detector.last_score, self._box) if self._detector.showing else None


class DeathLook:
    """The dialog of a dead character."""

    def __init__(self, kit: Kit) -> None:
        self._finder = _dialog_finder(kit, REVIVE)

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        found = self._finder.find(view.gray, view.scale)
        return None if found is None else _sight_of(What.DEATH, found)


class MaxMesoLook:
    """The message that no more mesos can be earned today. Seen each time its lines confirm it again."""

    def __init__(self, kit: Kit) -> None:
        self._finder = BannerFinder(kit.picture(MESSAGE, Decode.COLOUR))
        self._detector = MesoCapDetector()

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        match = self._finder.find(view.image, view.scale)
        if not self._detector.update(match, view.now) or match.at is None:
            return None
        width, height = (side * share for side, share in zip(self._finder.size, view.scale, strict=True))
        return Sight(What.MAX_MESO, match.score, client_box(*match.at, width, height))


class LostGameLook:
    """A game that is lost while its window may still be there.

    First the client's own error box, which no frame shows. Then, only while no player is on a
    minimap, the dialog of a lost connection and the login screen, each on two looks in a row.
    The window itself being gone is the state ``client_closed`` and no business of a watcher.
    """

    def __init__(self, kit: Kit) -> None:
        self._desktop: Desktop | None = kit.desktop()
        self._screens = tuple(
            (what, _dialog_finder(kit, dialog))
            for what, dialog in ((What.DISCONNECTED, DISCONNECTED), (What.LOGIN_SCREEN, LOGIN))
        )
        self._streak = 0

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        dialog = None if self._desktop is None else find_client_dialog(self._desktop)
        if dialog is not None:
            return Sight(What.CLIENT_ERROR, text=dialog.text)
        sight = None if view.frame_seq == NO_FRAME or view.has_player else self._screen(view)
        self._streak = 0 if sight is None else self._streak + 1
        return sight if self._streak >= SCREEN_CHECKS else None

    def _screen(self, view: View) -> Sight | None:
        for what, finder in self._screens:
            found = finder.find(view.gray, view.scale)
            if found is not None:
                return _sight_of(what, found)
        return None
