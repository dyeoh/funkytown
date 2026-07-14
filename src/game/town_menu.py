"""
Town Menu Controller
=====================

Controller for the expandable town sidebar menu (left side of screen).
The sidebar is accessed by clicking the expand arrow that appears when
the character is in a town map.

Provides convenience methods to click menu items like Storage,
Ardentmill, Dimensional Mirror, etc.

The town menu is only available while idle in a town map.
"""

import time

from src.common import config, utils
from src.common.bot_state import BotState
from src.common.templates import TOWN_QUICK_MOVE, load_template, thresholds
from src.common.timing import adaptive_sleep
from src.common.ui_interfaces import DetectionResult, WindowInterface
from src.common.vkeys import operational_click

# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
# The "Quick Move" pill button that opens the sidebar. Imported from the
# central registry rather than re-loaded here, so the startup health check
# (main.py) and the matching below can never drift to different files.

# Menu item icons
STORAGE_ICON = load_template('ui/storage/icon.png')

# Thresholds
_TH_EXPAND = thresholds.DEFAULT
_TH_ITEM = thresholds.DEFAULT

# Timing
_EXPAND_WAIT = 1.0
_ITEM_FIND_TIMEOUT = 3.0


class TownMenu(WindowInterface):
    """
    Controller for the expandable town sidebar menu.

    The sidebar appears on the left side of the screen when in a town map.
    Clicking the expand arrow reveals menu items like Storage,
    Ardentmill, Dimensional Mirror, etc.

    Usage:
        from src.game import town_menu

        if town_menu.click_storage():
            print("Storage opened")
    """

    VALID_STATES = frozenset({BotState.IDLE})

    def __init__(self):
        super().__init__(name="TownMenu")

    # ------------------------------------------------------------------
    # WindowInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """
        Detect if the town menu sidebar is expanded.

        Checks for menu item icons (e.g., Storage) which are only
        visible when the sidebar is open.
        """
        if STORAGE_ICON is None:
            return DetectionResult(found=False)

        return self.detect_template(STORAGE_ICON, threshold=_TH_ITEM)

    def _do_open(self) -> bool:
        """
        Open the sidebar by clicking the expand arrow.

        Returns:
            True if the expand arrow was found and clicked.
        """
        if TOWN_QUICK_MOVE is None:
            print(f"[{self.name}] No expand arrow template loaded")
            return False

        return self.click_template(TOWN_QUICK_MOVE, threshold=_TH_EXPAND)

    def _do_close(self) -> bool:
        """
        Close the sidebar by clicking the expand arrow again (toggle).

        Returns:
            True if the action was performed.
        """
        if TOWN_QUICK_MOVE is None:
            return False

        return self.click_template(TOWN_QUICK_MOVE, threshold=_TH_EXPAND)

    # ------------------------------------------------------------------
    # Public — Menu Item Actions
    # ------------------------------------------------------------------

    def click_storage(self) -> bool:
        """
        Open the sidebar and click the Storage menu item.

        Returns:
            True if Storage was found and clicked.
        """
        return self._click_item(STORAGE_ICON, "Storage")

    # ------------------------------------------------------------------
    # Internal — Item Click
    # ------------------------------------------------------------------

    def _click_item(self, template, label: str) -> bool:
        """
        Open the sidebar if needed, then click a menu item.

        Args:
            template: Template image of the menu item icon.
            label: Human-readable name for logging.

        Returns:
            True if the item was found and clicked.
        """
        if template is None:
            print(f"[{self.name}] No template for {label}")
            return False

        # Ensure sidebar is open
        if not self.is_open(use_cache=False):
            if not self.open(timeout=5.0, max_attempts=2):
                print(f"[{self.name}] Could not expand sidebar for {label}")
                return False
            adaptive_sleep(_EXPAND_WAIT)

        # Find and click the item
        start = time.time()
        while time.time() - start < _ITEM_FIND_TIMEOUT:
            frame = config.capture.frame
            if frame is None:
                adaptive_sleep(0.2)
                continue

            matches = utils.multi_match_scaled(frame, template, threshold=_TH_ITEM)
            if matches:
                best = min(matches, key=lambda p: p[0])
                window = config.capture.window
                target = (
                    round(best[0] + window['left']),
                    round(best[1] + window['top'])
                )
                operational_click(target, button='left')
                adaptive_sleep(0.5)
                print(f"[{self.name}] Clicked {label}")
                return True

            adaptive_sleep(0.3)

        print(f"[{self.name}] Could not find {label} in sidebar")
        return False

    def is_in_town(self) -> bool:
        """
        Check if the expand arrow is visible (indicates player is in a town).

        Returns:
            True if the expand arrow template is found.
        """
        if TOWN_QUICK_MOVE is None:
            return False

        result = self.detect_template(TOWN_QUICK_MOVE, threshold=_TH_EXPAND)
        return result.found


# Singleton instance
town_menu = TownMenu()
