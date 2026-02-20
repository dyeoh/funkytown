"""
Game Guide Controller
======================

Controller for the in-game Guide travel system.

Opens the ESC menu → Adventure → Guide, then clicks a destination
(e.g., Henesys) to teleport there.
"""

import time

from src.common import config, utils
from src.common.templates import load_template
from src.common.vkeys import operational_click, operational_press
from src.common.bot_state import BotState
from src.common.ui_interfaces import WindowInterface, DetectionResult


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
GUIDE_HENESYS = load_template('ui/navigation/guide_henesys.png')

# Threshold
_TH_DESTINATION = 0.90


class GameGuide(WindowInterface):
    """
    Controller for the in-game Guide (quick-travel) UI.

    Opens the Guide via ESC → Adventure → Guide, then clicks a
    destination template to teleport.

    Usage:
        from src.game import game_guide

        game_guide.travel_henesys()
    """

    VALID_STATES = frozenset({BotState.IDLE, BotState.ENABLED})

    def __init__(self):
        super().__init__(name="GameGuide")

    # ------------------------------------------------------------------
    # WindowInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """
        Detect if the Guide window is open.

        Uses the Henesys destination as a proxy — if any known
        destination template is visible, the Guide is open.
        """
        if GUIDE_HENESYS is None:
            return DetectionResult(found=False)
        return self.detect_template(GUIDE_HENESYS, threshold=_TH_DESTINATION)

    def _do_open(self) -> bool:
        """Open the Guide via ESC menu → Adventure → Guide."""
        from src.game.game_menu import game_menu
        return game_menu.click_guide()

    def _do_close(self) -> bool:
        """Close the Guide by pressing ESC."""
        operational_press('escape', 1, down_time=0.5)
        return True

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def travel_henesys(self) -> bool:
        """Open the Guide and click the Henesys destination to teleport.

        Returns:
            True if the teleport was initiated, False on failure.
        """
        print("Traveling to Henesys...")

        if not self.open(timeout=10.0, max_attempts=3):
            print("[!] Could not open Guide. Aborting travel to Henesys.")
            return False

        # Find and click Henesys
        if not self.click_template(GUIDE_HENESYS, threshold=_TH_DESTINATION):
            print("[!] Could not find Henesys in Guide. Aborting.")
            self.close()
            return False

        time.sleep(0.3)
        return True


# Singleton instance
game_guide = GameGuide()
