"""One look of each watcher: a ``View`` in, a ``Sight`` or None out.

What is seen and when it counts is the libraries' (``maple_solver``, ``maple_vision``), ported from
the legacy notifier with its thresholds. Here it is only asked, and its answer put in one form.
Each object belongs to the watcher thread.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Protocol

from maple_solver.entry_notice.detector import NoticeDetector
from maple_solver.entry_notice.matching import NoticeMatcher
from maple_solver.entry_notice.matching import Sighting as NoticeSighting
from maple_solver.entry_notice.text import Weights, text_score
from maple_solver.lie_detector.minigames import Minigame, MinigameDetector, TitleFinder, window_box
from maple_solver.lie_detector.panel import PANEL_H, PANEL_W, PanelDetector, PanelFinder
from maple_solver.lie_detector.room_of_truth import RoomOfTruthDetector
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
SCREEN_CHECKS = 2  # frames in a row that must show the login screen or its dialog


class Look(Protocol):
    """What a watcher does in its turn."""

    def look(self, view: View) -> Sight | None:
        """What it sees now, on every look for as long as it sees it; None for nothing."""
        ...

    def reset(self) -> None:
        """Forget what earlier looks have led to: the next frame has nothing to do with them."""
        ...


def _dialog_finder(kit: Kit, dialog: Dialog) -> DialogFinder:
    return DialogFinder(dialog, kit.picture(dialog.asset_id, Decode.GRAY))


def _sight_of(what: What, found: Found) -> Sight:
    box = found.box
    return Sight(what, found.score, client_box(box.left, box.top, box.width, box.height))


class RuneLook:
    """A rune's symbol on the minimap. Without a place it is no sight."""

    def __init__(self, kit: Kit) -> None:
        self._finder = RuneFinder(kit.picture(SYMBOL, Decode.COLOUR))

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        if view.minimap is None or view.minimap_box is None:
            return None
        hit = self._finder.find(view.minimap, view.scale)
        if hit is None:
            return None
        width, height = self._finder.size(view.scale)
        left, top = view.minimap_box.left + hit.x - width // 2, view.minimap_box.top + hit.y - height // 2
        box = client_box(left, top, width, height)
        return None if box is None else Sight(What.RUNE, hit.score, box)

    def reset(self) -> None:
        """See ``Look``. It remembers nothing."""


class EntryNoticeLook:
    """The moving "Click N times" notice, before the Lie Detector itself.

    The game MENU has rows of text at the notice's line pitch and passes for it; its header tells
    the two apart, as in legacy. What the text check makes of the notice is only recorded, and
    nothing when its model is missing.
    """

    def __init__(self, kit: Kit) -> None:
        self._matcher, self._clock = NoticeMatcher(kit.picture(NOTICE_TEXT, Decode.GRAY)), kit.clock
        self._menu = _dialog_finder(kit, GAME_MENU)
        self._weights: Weights | None = kit.text_weights()
        self.reset()

    def reset(self) -> None:
        """See ``Look``."""
        self._detector = NoticeDetector(self._matcher, self._clock)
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

    def _begins(self, view: View, found: NoticeSighting) -> bool:
        """The two checks that are made once: False when it is the MENU, and then all is forgotten."""
        if self._menu.find(view.gray, view.scale) is not None:
            self._detector.reset()
            return False
        self._showing = True
        self._text_score = None if self._weights is None else text_score(self._weights, view.image, found)
        return True


class TextPanelLook:
    """The Lie Detector's text captcha."""

    def __init__(self) -> None:
        self._finder = PanelFinder()
        self.reset()

    def reset(self) -> None:
        """See ``Look``."""
        self._detector = PanelDetector(self._finder)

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
        self._finder = TitleFinder({family: kit.picture(name) for family, name in TITLES.items()})
        self.reset()

    def reset(self) -> None:
        """See ``Look``."""
        self._detector = MinigameDetector(self._finder)

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        self._detector.update(view.image)
        score, family, at = self._detector.last
        if not self._detector.showing or family is None or at is None:
            return None
        return Sight(What(family.value), score, client_box(*window_box(family, at, view.image)))


class RoomOfTruthLook:
    """The jail a failed or missed Lie Detector leads to.

    When a stay is over is the ``Presence``'s to say, as for everything else. So the detector is
    told to forget it at the first miss, and not after legacy's 120: two rules, one by time and one
    by looks, would drift apart on a slow machine, and a return to the jail would go unseen.
    """

    def __init__(self, kit: Kit) -> None:
        self._label = kit.picture(JAIL_LABEL, Decode.COLOUR)
        self.reset()

    def reset(self) -> None:
        """See ``Look``."""
        self._detector = RoomOfTruthDetector(self._label, gone=1)

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        self._detector.update(view.image)
        at = self._detector.last_at
        if not self._detector.showing or at is None:
            return None
        box = client_box(*at, self._label.shape[1], self._label.shape[0])
        return Sight(What.ROOM_OF_TRUTH, self._detector.last_score, box)


class DeathLook:
    """The dialog of a dead character."""

    def __init__(self, kit: Kit) -> None:
        self._finder = _dialog_finder(kit, REVIVE)

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        found = self._finder.find(view.gray, view.scale)
        return None if found is None else _sight_of(What.DEATH, found)

    def reset(self) -> None:
        """See ``Look``. It remembers nothing."""


class MaxMesoLook:
    """The message that no more mesos can be earned today. Seen each time its lines confirm it again."""

    def __init__(self, kit: Kit) -> None:
        self._finder = BannerFinder(kit.picture(MESSAGE, Decode.COLOUR))
        self.reset()

    def reset(self) -> None:
        """See ``Look``."""
        self._detector = MesoCapDetector()

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        match = self._finder.find(view.image, view.scale)
        if not self._detector.update(match, view.now) or match.at is None:
            return None
        return Sight(What.MAX_MESO, match.score, client_box(*match.at, *self._finder.size(view.scale)))


class LostGameLook:
    """A game that is lost while its window may still be there.

    First the client's own error box, which no frame shows. Then, only while no player is on a
    minimap, the dialog of a lost connection and the login screen, each on two frames in a row. A
    frame that is still on screen at the next look is not searched again and proves nothing new.
    The window itself being gone is the state ``client_closed`` and no business of a watcher.
    """

    def __init__(self, kit: Kit) -> None:
        self._desktop: Desktop | None = kit.desktop()
        self._screens = tuple(
            (what, _dialog_finder(kit, dialog))
            for what, dialog in ((What.DISCONNECTED, DISCONNECTED), (What.LOGIN_SCREEN, LOGIN))
        )
        self.reset()

    def reset(self) -> None:
        """See ``Look``."""
        self._frame_seq = NO_FRAME  # of the frame last searched
        self._sight: Sight | None = None  # what it showed
        self._streak = 0  # frames in a row that showed something

    def look(self, view: View) -> Sight | None:
        """See ``Look``."""
        dialog = None if self._desktop is None else find_client_dialog(self._desktop)
        if dialog is not None:
            return Sight(What.CLIENT_ERROR, text=dialog.text)
        if view.frame_seq == NO_FRAME:
            self.reset()
        elif view.frame_seq != self._frame_seq:
            self._frame_seq = view.frame_seq
            self._sight = None if view.has_player else self._screen(view)
            self._streak = 0 if self._sight is None else self._streak + 1
        return self._sight if self._streak >= SCREEN_CHECKS else None

    def _screen(self, view: View) -> Sight | None:
        for what, finder in self._screens:
            found = finder.find(view.gray, view.scale)
            if found is not None:
                return _sight_of(what, found)
        return None
