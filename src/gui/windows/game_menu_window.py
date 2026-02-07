"""
Game Menu Window (ESC / Hamburger Menu)
========================================

Central controller for the in-game ESC menu triggered by:
- Clicking the hamburger/menu icon in the quickslot bar (primary, always opens)
- Pressing ESC when no other windows are open (secondary, closes windows first)

The menu provides access to all game systems organized in columns:
    Character, Item, Combat, Adventure, Community, Event·Mileage, Etc

Bottom bar quick actions:
    Cash Shop, Maple Auction, CH. Channel, Change Character,
    HotKey, Game Settings, Exit Game

Restrictions:
    - Only available while in the game world
    - Cannot be accessed from Cash Shop or login screen states
"""

import time

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.common.templates import load_template, thresholds
from src.common.vkeys import operational_click, operational_press, release_all_keys, press
from src.common.bot_state import BotState
from src.gui.windows import (
    WindowInterface,
    GameContext,
    DetectionResult,
    CursorSafety,
)


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------

# Hamburger / menu icon in quickslot bar (for opening + game-world detection)
MENU_ICON = load_template('ui/game/quickslot/menu_icon.png')

# Column headers (for detecting the menu is open)
MENU_CHARACTER_HEADER = load_template('menu_character_header.png')
MENU_ADVENTURE_HEADER = load_template('menu_adventure_header.png')

# Menu item buttons — Character column
MENU_UNION = load_template('menu_union.png')

# Menu item buttons — Item column
MENU_EQUIP = load_template('menu_equip.png')
MENU_INVENTORY = load_template('menu_inventory.png')

# Menu item buttons — Adventure column
MENU_GUIDE = load_template('menu_guide.png')

# Menu item buttons — Event·Mileage column
MENU_DAILY_GIFT = load_template('menu_daily_gift.png')

# Bottom bar buttons
MENU_CS = load_template('menu_cs.png')
MENU_CHANGE_CHARACTER = load_template('menu_change_character.png')


# ---------------------------------------------------------------------------
# Thresholds & Delays
# ---------------------------------------------------------------------------
_TH_HEADER = 0.80       # Column headers
_TH_BUTTON = 0.85       # Menu item buttons
_TH_ICON = thresholds.MENU_ICON

_MENU_SETTLE = 0.8      # Time for menu to render after ESC


class GameMenuWindow(WindowInterface):
    """
    Controller for the in-game ESC / hamburger menu.

    Provides two opening strategies:
        open()        — Click hamburger icon (deterministic, always opens)
        open_via_esc() — Press ESC repeatedly (closes other windows first)

    And convenience methods for clicking specific menu items:
        click_equip(), click_inventory(), click_cash_shop_button(),
        click_guide(), click_daily_gift(), click_change_character(),
        click_maple_union()

    State restrictions: Cannot be used while in Cash Shop state.
    """

    # Bot states where the game menu is NOT accessible
    _BLOCKED_STATES = (BotState.CASH_SHOP,)

    def __init__(self):
        super().__init__(name="GameMenu")

    # ------------------------------------------------------------------
    # WindowInterface ABC
    # ------------------------------------------------------------------

    def get_valid_contexts(self):
        """Menu is available in-game (town or hunting)."""
        return [GameContext.IN_GAME_TOWN, GameContext.IN_GAME_HUNTING]

    def _detect_open(self) -> DetectionResult:
        """Detect the menu by looking for the Character column header."""
        return self.detect_template(
            MENU_CHARACTER_HEADER,
            threshold=_TH_HEADER,
            move_cursor_safe=True,
        )

    def _do_open(self) -> bool:
        """Open the menu by clicking the hamburger icon in the quickslot bar."""
        if self._is_blocked():
            return False

        release_all_keys()
        adaptive_sleep(timing.get('frame_stabilize'))

        # Find hamburger icon
        CursorSafety.move_cursor_safe()
        frame = config.capture.frame
        if frame is None:
            return False

        matches = utils.multi_match(frame, MENU_ICON, threshold=_TH_ICON)
        if not matches:
            return False

        pos = min(matches, key=lambda p: p[0])
        window = config.capture.window
        target = (
            round(pos[0] + window['left']),
            round(pos[1] + window['top']),
        )
        operational_click(target, button='left')
        adaptive_sleep(timing.get('menu_open_wait'))
        return True

    def _do_close(self) -> bool:
        """Close the menu by pressing ESC."""
        release_all_keys()
        press('esc', 1, down_time=0.5)
        adaptive_sleep(timing.get('menu_close_wait'))
        return True

    # ------------------------------------------------------------------
    # Alternative Open Methods
    # ------------------------------------------------------------------

    def open_via_esc(self, max_attempts: int = 5) -> bool:
        """
        Open the menu by pressing ESC.

        If other windows are open, ESC closes them first. Keeps pressing
        until the menu is detected or max_attempts is reached.

        Returns:
            True if the menu is now open
        """
        if self._is_blocked():
            return False

        if self.is_open(use_cache=False):
            return True

        for attempt in range(max_attempts):
            operational_press('esc', 1, down_time=0.5)
            time.sleep(_MENU_SETTLE)
            if self.is_open(use_cache=False):
                return True

        print(f"[{self.name}] Failed to open via ESC after {max_attempts} attempts")
        return False

    # ------------------------------------------------------------------
    # Open + Click Combined Operations
    # ------------------------------------------------------------------

    def open_and_click(self, template, threshold: float = _TH_BUTTON,
                       label: str = "", max_attempts: int = 5) -> bool:
        """
        Open the menu via ESC and click a specific menu item.

        Checks for the target template first (in case the menu is already
        open), then presses ESC if not found. This avoids toggling the
        menu closed if it's already open.

        Args:
            template: Template image to find and click
            threshold: Match threshold
            label: Human-readable name for logging
            max_attempts: Max ESC presses before giving up

        Returns:
            True if the template was found and clicked
        """
        if self._is_blocked():
            print(f"[{self.name}] Cannot open menu in current state")
            return False

        for attempt in range(max_attempts):
            # Check if target is already visible (menu may already be open)
            CursorSafety.move_cursor_safe()
            frame = config.capture.frame
            if frame is not None:
                matches = utils.multi_match(frame, template, threshold=threshold)
                if matches:
                    pos = min(matches, key=lambda p: p[0])
                    window = config.capture.window
                    target = (
                        round(pos[0] + window['left']),
                        round(pos[1] + window['top']),
                    )
                    operational_click(target, button='left')
                    return True

            # Template not visible — press ESC to open menu / close other windows
            operational_press('esc', 1, down_time=0.5)
            time.sleep(_MENU_SETTLE)

        if label:
            print(f"[{self.name}] Could not find {label} in menu")
        return False

    def open_and_get_position(self, template, threshold: float = _TH_BUTTON,
                              label: str = "", max_attempts: int = 5):
        """
        Open the menu via ESC and return the screen position of a template.

        Useful when callers need to click at an offset from a menu element
        (e.g., clicking a specific row below a column header).

        Args:
            template: Template image to find
            threshold: Match threshold
            label: Human-readable name for logging
            max_attempts: Max ESC presses before giving up

        Returns:
            (x, y) screen position tuple, or None if not found
        """
        if self._is_blocked():
            return None

        for attempt in range(max_attempts):
            CursorSafety.move_cursor_safe()
            frame = config.capture.frame
            if frame is not None:
                matches = utils.multi_match(frame, template, threshold=threshold)
                if matches:
                    pos = min(matches, key=lambda p: p[0])
                    window = config.capture.window
                    return (
                        round(pos[0] + window['left']),
                        round(pos[1] + window['top']),
                    )

            operational_press('esc', 1, down_time=0.5)
            time.sleep(_MENU_SETTLE)

        if label:
            print(f"[{self.name}] Could not find {label} in menu")
        return None

    # ------------------------------------------------------------------
    # Convenience Click Methods
    # ------------------------------------------------------------------

    def click_equip(self) -> bool:
        """Open menu and click Item → Equip."""
        return self.open_and_click(MENU_EQUIP, label="Equip")

    def click_inventory(self) -> bool:
        """Open menu and click Item → Inventory."""
        return self.open_and_click(MENU_INVENTORY, label="Inventory")

    def click_cash_shop_button(self) -> bool:
        """Open menu and click the Cash Shop button (bottom bar)."""
        return self.open_and_click(MENU_CS, label="Cash Shop")

    def click_guide(self) -> bool:
        """Open menu and click Adventure → Guide."""
        return self.open_and_click(MENU_GUIDE, label="Guide")

    def click_daily_gift(self) -> bool:
        """Open menu and click Event·Mileage → Daily Gift."""
        return self.open_and_click(MENU_DAILY_GIFT, label="Daily Gift")

    def click_change_character(self) -> bool:
        """Open menu and click the Change Character button (bottom bar)."""
        return self.open_and_click(MENU_CHANGE_CHARACTER, label="Change Character")

    def click_maple_union(self) -> bool:
        """Open menu and click Character → Maple Union."""
        return self.open_and_click(MENU_UNION, label="Maple Union")

    # ------------------------------------------------------------------
    # Game World Detection
    # ------------------------------------------------------------------

    def is_in_game_world(self) -> bool:
        """Check if we're in the game world by detecting the menu icon."""
        CursorSafety.move_cursor_safe()
        frame = config.capture.frame
        if frame is None:
            return False
        matches = utils.multi_match(frame, MENU_ICON, threshold=_TH_ICON)
        return bool(matches)

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    def _is_blocked(self) -> bool:
        """Check if the menu cannot be opened in the current state."""
        state = config.state_manager.state
        if state in self._BLOCKED_STATES:
            print(f"[{self.name}] Menu not available in {state.value} state")
            return True
        return False


# Singleton instance
game_menu_window = GameMenuWindow()
