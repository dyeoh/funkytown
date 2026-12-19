"""
Game Menu Controller (ESC / Hamburger Menu)
=============================================

Controller for the in-game ESC menu triggered by:
- Clicking the hamburger/menu icon in the quickslot bar (primary, always opens)
- Pressing ESC when no other windows are open (secondary, closes windows first)

The menu provides access to all game systems organized in columns:
    Character, Item, Combat, Adventure, Community, Event·Mileage, Etc

Bottom bar quick actions:
    Cash Shop, Maple Auction, CH. Channel, Change Character,
    HotKey, Game Settings, Exit Game

Valid states: IDLE, ENABLED, ARDENT (any in-game state)
"""

import time

from src.common import config, utils
from src.common.bot_state import BotState
from src.common.templates import load_template, thresholds
from src.common.timing import adaptive_sleep, timing
from src.common.ui_interfaces import CursorSafety, DetectionResult, WindowInterface
from src.common.vkeys import operational_click, operational_press, release_all_keys

# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------

# Hamburger / menu icon in quickslot bar (for opening + game-world detection)
MENU_ICON = load_template('ui/game/quickslot/menu_icon.png')

# Column headers (for detecting the menu is open)
MENU_CHARACTER_HEADER = load_template('ui/menu/character_header.png')
MENU_ADVENTURE_HEADER = load_template('ui/menu/adventure_header.png')

# Menu item buttons — Character column
MENU_UNION = load_template('ui/menu/union.png')

# Menu item buttons — Item column
MENU_EQUIP = load_template('ui/menu/equip.png')
MENU_INVENTORY = load_template('ui/menu/inventory.png')

# Menu item buttons — Adventure column
MENU_GUIDE = load_template('ui/menu/guide.png')

# Menu item buttons — Event·Mileage column
MENU_DAILY_GIFT = load_template('ui/menu/daily_gift.png')

# Bottom bar buttons
MENU_CS = load_template('ui/menu/cs.png')
MENU_CHANGE_CHARACTER = load_template('ui/menu/change_character.png')


# ---------------------------------------------------------------------------
# Thresholds & Delays
# ---------------------------------------------------------------------------
_TH_HEADER = thresholds.DEFAULT           # Column headers
_TH_BUTTON = thresholds.GAME_MENU_BUTTON  # Menu item buttons
_TH_ICON = thresholds.MENU_ICON

_MENU_SETTLE = 0.8      # Time for menu to render after ESC
_MENU_OPEN_TIMEOUT = 2.0  # ESC -> MENU header visible (v255 fade-in)
_MENU_FADE_TIMEOUT = 1.5  # MENU open -> its items readable
_FRAME_SETTLE = 0.1       # let capture deliver a frame after moving the cursor


class GameMenu(WindowInterface):
    """
    Controller for the in-game ESC / hamburger menu.

    Provides two opening strategies:
        open()        — Click hamburger icon (deterministic, always opens)
        open_via_esc() — Press ESC repeatedly (closes other windows first)

    And convenience methods for clicking specific menu items:
        click_equip(), click_inventory(), click_cash_shop_button(),
        click_guide(), click_daily_gift(), click_change_character(),
        click_maple_union()

    State restrictions: Only available in-game (IDLE, ENABLED, ARDENT).
    """

    # Game menu is available in any in-game state
    VALID_STATES = frozenset({BotState.IDLE, BotState.ENABLED, BotState.ARDENT})

    def __init__(self):
        super().__init__(name="GameMenu")

    # ------------------------------------------------------------------
    # WindowInterface ABC
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """Detect the menu by looking for the Character column header."""
        return self.detect_template(
            MENU_CHARACTER_HEADER,
            threshold=_TH_HEADER,
            move_cursor_safe=True,
        )

    def _do_open(self) -> bool:
        """Open the menu by clicking the hamburger icon in the quickslot bar."""
        release_all_keys()
        adaptive_sleep(timing.get('frame_stabilize'))

        # Find hamburger icon
        CursorSafety.move_cursor_safe()
        frame = config.capture.frame
        if frame is None:
            return False

        matches = utils.multi_match_scaled(frame, MENU_ICON, threshold=_TH_ICON)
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
        """Close the menu by pressing ESC.

        With operational_press: the menu is closed while the bot is not in its
        farming state (the midnight swap runs with the bot idle), and press()
        sends nothing then. Both VMs, 2026-12-20: the MENU stayed open and the
        swap stopped at "Store pets".
        """
        release_all_keys()
        operational_press('esc', 1, down_time=0.5)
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
        if not self._check_state():
            return False

        if self.is_open(use_cache=False):
            return True

        for _attempt in range(max_attempts):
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
        if not self._check_state():
            print(f"[{self.name}] Cannot open menu in current state")
            return False

        target = self.open_and_get_position(template, threshold, label, max_attempts)
        if target is None:
            return False
        operational_click(target, button='left')
        return True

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
        if not self._check_state():
            return None

        # v255: ESC toggles the MENU, and the MENU fades in. Pressing ESC
        # whenever the target isn't visible yet closed a menu that was still
        # fading in, so: ESC only while the MENU is closed (header absent),
        # and once it is open, wait out the fade instead of toggling it.
        for _attempt in range(max_attempts):
            pos = self._find(template, threshold)
            if pos is not None:
                return pos
            if self._menu_open():
                pos = self._wait_for(template, threshold, _MENU_FADE_TIMEOUT)
                if pos is not None:
                    return pos
                break  # MENU is open and the item is not on it
            operational_press('esc', 1, down_time=0.3)
            self._wait_until(self._menu_open, _MENU_OPEN_TIMEOUT)

        if label:
            print(f"[{self.name}] Could not find {label} in menu")
        return None

    def _find(self, template, threshold: float):
        """Screen position of TEMPLATE in a fresh frame (leftmost match), or None."""
        CursorSafety.move_cursor_safe()
        time.sleep(_FRAME_SETTLE)
        frame = config.capture.frame
        if frame is None:
            return None
        matches = utils.multi_match_scaled(frame, template, threshold=threshold)
        if not matches:
            return None
        pos = min(matches, key=lambda p: p[0])
        window = config.capture.window
        return (round(pos[0] + window['left']), round(pos[1] + window['top']))

    def _menu_open(self) -> bool:
        return self._find(MENU_CHARACTER_HEADER, _TH_HEADER) is not None

    def _wait_for(self, template, threshold: float, timeout: float):
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            pos = self._find(template, threshold)
            if pos is not None:
                return pos
        return None

    @staticmethod
    def _wait_until(condition, timeout: float) -> bool:
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            if condition():
                return True
        return False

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
        matches = utils.multi_match_scaled(frame, MENU_ICON, threshold=_TH_ICON)
        return bool(matches)


# Singleton instance
game_menu = GameMenu()
