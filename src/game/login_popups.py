"""
Post-Login Popups
==================

Clears the popups the client stacks up right after a character loads:

    - the MapleSEA Website panel (embedded browser; closed with its X)
    - system notices such as "All Union Stats have been reset." [OK]
      (UI/Basic.img/sysPop: the same OK button as assets/ui/buttons/ok.png)

A system popup that also offers Cancel is a question, not a notice, so it is
cancelled (ESC) rather than confirmed.
"""

from src.common import config
from src.common.templates import load_template
from src.common.timing import adaptive_sleep
from src.common.ui_interfaces import DetectionResult, UIInterface
from src.common.vkeys import operational_click, operational_press

WEBSITE_HEADER = load_template('ui/dialog/website_header.png')
OK_BUTTON = load_template('ui/buttons/ok.png')
CANCEL_BUTTON = load_template('ui/buttons/cancel.png')

_TH_POPUP = 0.85
# The header crop's close X sits this far right of the crop's center (reference px)
_WEBSITE_CLOSE_DX = 105
_MAX_POPUPS = 6
_POPUP_CLOSE_DELAY = 1.0


class LoginPopups(UIInterface):
    """Detects and dismisses popups shown on entering the game."""

    def __init__(self):
        super().__init__(name="LoginPopups")

    def _detect(self) -> DetectionResult:
        for template in (WEBSITE_HEADER, OK_BUTTON):
            if template is None:
                continue
            result = self.detect_template(template, threshold=_TH_POPUP)
            if result.found:
                return result
        return DetectionResult(found=False)

    def dismiss_all(self) -> int:
        """Close popups until none is left (bounded). Returns how many were closed."""
        closed = 0
        for _ in range(_MAX_POPUPS):
            if not self._dismiss_one():
                break
            closed += 1
            adaptive_sleep(_POPUP_CLOSE_DELAY)
        if closed:
            print(f"[{self.name}] Closed {closed} popup(s)")
        return closed

    def _dismiss_one(self) -> bool:
        if self._close_website_panel():
            return True
        return self._answer_system_popup()

    def _close_website_panel(self) -> bool:
        if WEBSITE_HEADER is None:
            return False
        result = self.detect_template(WEBSITE_HEADER, threshold=_TH_POPUP)
        if not result.found or result.position is None:
            return False
        window = config.capture.window
        dx = round(_WEBSITE_CLOSE_DX * window.get('scale_x', 1.0))
        target = (round(result.position[0] + window['left'] + dx),
                  round(result.position[1] + window['top']))
        print(f"[{self.name}] Closing the MapleSEA Website panel")
        operational_click(target, button='left')
        return True

    def _answer_system_popup(self) -> bool:
        if OK_BUTTON is None:
            return False
        if not self.detect_template(OK_BUTTON, threshold=_TH_POPUP).found:
            return False
        if CANCEL_BUTTON is not None and self.detect_template(CANCEL_BUTTON, threshold=_TH_POPUP).found:
            print(f"[{self.name}] Question popup (OK/Cancel) -- cancelling")
            operational_press('esc', 1, down_time=0.3)
            return True
        print(f"[{self.name}] Confirming notice popup")
        return self.click_template(OK_BUTTON, threshold=_TH_POPUP)


login_popups = LoginPopups()
