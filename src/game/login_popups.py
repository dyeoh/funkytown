"""
In-Game Popups
===============

Closes windows that block the character, both right after login and while
farming (Notifier stray-window check):

    - the game MENU window (closed with its X; ESC would toggle it, and ESC is
      also what opens it when nothing else is open)
    - the MapleSEA Website panel (embedded browser; closed with its X)
    - system notices such as "All Union Stats have been reset." or "You do not
      have a pet that can be fed." [OK]
      (UI/Basic.img/sysPop: the same OK button as assets/ui/buttons/ok.png)

A system popup that also offers Cancel is a question, not a notice, so it is
cancelled (ESC) rather than confirmed.
"""

import cv2

from src.common import config, utils
from src.common.templates import load_template
from src.common.timing import adaptive_sleep
from src.common.ui_interfaces import DetectionResult, UIInterface
from src.common.vkeys import operational_click, operational_press

WEBSITE_HEADER = load_template('ui/dialog/website_header.png')
OK_BUTTON = load_template('ui/buttons/ok.png')
CANCEL_BUTTON = load_template('ui/buttons/cancel.png')
MENU_HEADER = load_template('ui/menu/character_header.png')  # "Character" column of MENU

_TH_POPUP = 0.85
# Close-X offsets from each header template's center (reference px, 1366x768)
_WEBSITE_CLOSE_OFFSET = (105, 0)
_MENU_CLOSE_OFFSET = (904, -42)
_MAX_POPUPS = 6
_POPUP_CLOSE_DELAY = 1.0


class LoginPopups(UIInterface):
    """Detects and dismisses windows that block the character."""

    def __init__(self):
        super().__init__(name="Popups")

    def _detect(self) -> DetectionResult:
        for template in (MENU_HEADER, WEBSITE_HEADER, OK_BUTTON):
            position = self._find(template)
            if position is not None:
                return DetectionResult(found=True, position=(round(position[0]), round(position[1])))
        return DetectionResult(found=False)

    def dismiss_all(self) -> int:
        """Close popups until none is left (bounded). Returns how many were closed.

        Moves the cursor aside before each check; use dismiss_blocking() from
        loops that already hold a frame and must not move the cursor.
        """
        closed = 0
        for _ in range(_MAX_POPUPS):
            if self._dismiss_one(frame=None) is None:
                break
            closed += 1
            adaptive_sleep(_POPUP_CLOSE_DELAY)
        if closed:
            print(f"[{self.name}] Closed {closed} popup(s)")
        return closed

    def dismiss_blocking(self, frame) -> str | None:
        """Close one blocking window found in FRAME, without moving the cursor first.

        Returns what was closed ('menu', 'website', 'notice', 'question'), or None.
        """
        return self._dismiss_one(frame=frame)

    def close_menu(self, frame) -> bool:
        """Close the game MENU by its X if FRAME shows it; True when it did (no other window is touched).

        Matched on a grayscale of its own: utils' cached one goes by
        id(frame), which a later frame object reuses, and a caller acts on
        this answer for this very frame (the Lie Detector notice check).
        """
        if MENU_HEADER is None or frame is None:
            return False
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        matches = utils.multi_match(frame, MENU_HEADER, threshold=_TH_POPUP, gray=gray)
        if not matches:
            return False
        window = config.capture.window
        dx = _MENU_CLOSE_OFFSET[0] * window.get('scale_x', 1.0)
        dy = _MENU_CLOSE_OFFSET[1] * window.get('scale_y', 1.0)
        print(f"[{self.name}] Closing the game MENU")
        self._click_frame_point(matches[0][0] + dx, matches[0][1] + dy)
        return True

    # ------------------------------------------------------------------

    def _dismiss_one(self, frame) -> str | None:
        if self._close_by_x(MENU_HEADER, _MENU_CLOSE_OFFSET, frame, 'the game MENU'):
            return 'menu'
        if self._close_by_x(WEBSITE_HEADER, _WEBSITE_CLOSE_OFFSET, frame, 'the MapleSEA Website panel'):
            return 'website'
        return self._answer_system_popup(frame)

    def _find(self, template, frame=None) -> tuple[float, float] | None:
        """Center of TEMPLATE in FRAME (or a fresh frame after moving the cursor aside)."""
        if template is None:
            return None
        if frame is None:
            result = self.detect_template(template, threshold=_TH_POPUP)
            return result.position if result.found else None
        matches = utils.multi_match(frame, template, threshold=_TH_POPUP)
        return matches[0] if matches else None

    def _click_frame_point(self, x: float, y: float) -> None:
        window = config.capture.window
        operational_click((round(x + window['left']), round(y + window['top'])), button='left')

    def _close_by_x(self, header, offset, frame, label: str) -> bool:
        position = self._find(header, frame)
        if position is None:
            return False
        window = config.capture.window
        dx = offset[0] * window.get('scale_x', 1.0)
        dy = offset[1] * window.get('scale_y', 1.0)
        print(f"[{self.name}] Closing {label}")
        self._click_frame_point(position[0] + dx, position[1] + dy)
        return True

    def _answer_system_popup(self, frame) -> str | None:
        ok = self._find(OK_BUTTON, frame)
        if ok is None:
            return None
        if self._find(CANCEL_BUTTON, frame) is not None:
            print(f"[{self.name}] Question popup (OK/Cancel) -- cancelling")
            operational_press('esc', 1, down_time=0.3)
            return 'question'
        print(f"[{self.name}] Confirming notice popup")
        self._click_frame_point(*ok)
        return 'notice'


login_popups = LoginPopups()
