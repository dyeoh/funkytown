"""
World Map Controller
=====================

Controller for the in-game World Map bookmark travel system.

Opens the ESC menu → Adventure → World Map, navigates to the
Bookmark tab, and clicks the first saved bookmark to teleport.
Ensures the World Map UI is closed after traveling.
"""

import time

import interception

from src.common import config, utils
from src.common.bot_state import BotState
from src.common.templates import load_template, thresholds
from src.common.ui_interfaces import CursorSafety, DetectionResult, WindowInterface
from src.common.vkeys import operational_click, operational_press

# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
BOOKMARK_ICON = load_template('ui/navigation/bookmark_icon.png')
BOOKMARK_HEADER = load_template('ui/navigation/bookmark_header.png')
MENU_ICON = load_template('ui/game/quickslot/menu_icon.png')
MENU_ADVENTURE_HEADER = load_template('ui/menu/adventure_header.png')

# Offsets from Adventure header to World Map button
_WORLD_MAP_Y_OFFSET = 150

# Offset from bookmark header to first bookmark slot
_BOOKMARK_SLOT_Y_OFFSET = 32

# Thresholds
_TH_HEADER = thresholds.WORLD_MAP_HEADER
_TH_ICON = thresholds.DEFAULT

# Timeouts
_MAP_LOAD_TIMEOUT = 7.0
_BOOKMARK_FIND_TIMEOUT = 10.0


class WorldMap(WindowInterface):
    """
    Controller for the World Map bookmark travel UI.

    Opens the World Map via ESC → Adventure column, clicks the
    Bookmark tab, selects the first bookmark, and confirms travel.
    Verifies the map UI is closed after teleporting.

    Usage:
        from src.game import world_map

        world_map.travel_to_bookmark()
    """

    VALID_STATES = frozenset({BotState.IDLE, BotState.ENABLED})

    def __init__(self):
        super().__init__(name="WorldMap")

    # ------------------------------------------------------------------
    # WindowInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """Detect if the World Map is open via the bookmark icon."""
        if BOOKMARK_ICON is None:
            return DetectionResult(found=False)
        return self.detect_template(BOOKMARK_ICON, threshold=_TH_ICON)

    def _do_open(self) -> bool:
        """
        Open the World Map via ESC menu → Adventure → World Map.

        Returns:
            True if the open action was performed.
        """
        from src.game.game_menu import game_menu

        pos = game_menu.open_and_get_position(
            MENU_ADVENTURE_HEADER, label="Adventure"
        )
        if pos is None:
            return False

        # Click World Map (below Adventure header). The offset is in reference
        # pixels, so it must be scaled to the client like the template was.
        _, offset_y = utils.scale_offset(0, _WORLD_MAP_Y_OFFSET)
        target = (pos[0], pos[1] + offset_y)
        operational_click(target, button='left')
        return True

    def _do_close(self) -> bool:
        """Close the World Map by pressing ESC."""
        operational_press('escape', 1, down_time=0.5)
        return True

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def travel_to_bookmark(self) -> bool:
        """
        Open the World Map, navigate to the Bookmark tab,
        click the first bookmark, and confirm travel.

        Ensures the World Map UI is fully closed after teleporting.

        Returns:
            False if the World Map / bookmark could not be reached (nothing was
            clicked); True once the bookmark travel was confirmed.
        """
        print("Traveling to bookmark...")

        # Open World Map — first try to get the bookmark tab visible
        if not self._open_bookmark_tab():
            print("[!] Could not open World Map bookmark tab. Aborting travel.")
            return False

        # Find the bookmark header and click the first bookmark slot
        # Use BOOKMARK_HEADER (not BOOKMARK_ICON) — the header sits directly
        # above the bookmark list, so the Y offset to the first slot is small
        # and stable.  BOOKMARK_ICON is the tab icon at the top of the world
        # map and is too far above the slots.
        header_result = self.detect_template(BOOKMARK_HEADER, threshold=_TH_HEADER)
        if not header_result.found or header_result.position is None:
            print("[!] Lost bookmark header. Aborting travel.")
            self.close()
            return False

        window = config.capture.window
        _, slot_offset_y = utils.scale_offset(0, _BOOKMARK_SLOT_Y_OFFSET)
        target = (
            round(header_result.position[0] + window['left']),
            round(header_result.position[1] + window['top'] + slot_offset_y)
        )
        interception.move_to(target)
        interception.left_click(2)
        operational_press('enter', 1, down_time=0.5)

        time.sleep(1.5)

        # Wait for map to load (menu icon reappears)
        self._wait_for_map_load()

        # Ensure the World Map UI is closed
        self._ensure_closed()
        return True

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _open_bookmark_tab(self) -> bool:
        """
        Open the World Map and navigate to the Bookmark tab.

        Clicks the bookmark icon repeatedly until the bookmark header
        appears, indicating we're on the correct tab.

        Returns:
            True if the bookmark tab is visible.
        """
        # First, open the World Map via ESC menu
        from src.game.game_menu import game_menu

        pos = game_menu.open_and_get_position(
            MENU_ADVENTURE_HEADER, label="Adventure"
        )
        if pos is None:
            return False

        # Click World Map
        _, offset_y = utils.scale_offset(0, _WORLD_MAP_Y_OFFSET)
        target = (pos[0], pos[1] + offset_y)
        operational_click(target, button='left')
        time.sleep(0.5)

        # Navigate to bookmark tab
        start = time.time()
        while time.time() - start < _BOOKMARK_FIND_TIMEOUT:
            # Check if bookmark header is already visible
            header = utils.multi_match_scaled(config.capture.frame, BOOKMARK_HEADER,
                                       threshold=_TH_HEADER)
            if header:
                return True

            # Click the bookmark icon to switch tabs
            self._click_bookmark_icon()
            time.sleep(2)

        return False

    def _click_bookmark_icon(self):
        """Find and click the bookmark tab icon."""
        if BOOKMARK_ICON is None:
            return

        matches = utils.multi_match_scaled(config.capture.frame, BOOKMARK_ICON,
                                    threshold=_TH_ICON)
        if not matches:
            return

        pos = min(matches, key=lambda p: p[0])
        window = config.capture.window
        target = (
            round(pos[0] + window['left']),
            round(pos[1] + window['top'])
        )
        operational_click(target, button='left')
        time.sleep(0.5)

        # Move cursor away so template matching can find the icon again
        CursorSafety.move_cursor_safe()

    def _wait_for_map_load(self):
        """Wait for the game map to finish loading (menu icon reappears)."""
        if MENU_ICON is None:
            time.sleep(3)
            return

        start = time.time()
        while time.time() - start < _MAP_LOAD_TIMEOUT:
            print("Looking for menu icon...")
            matches = utils.multi_match_scaled(config.capture.frame, MENU_ICON,
                                        threshold=_TH_ICON)
            if matches:
                print("Map loaded")
                return
            time.sleep(0.5)

        print("[!] Map load detection timed out, continuing anyway")

    def _is_bookmark_icon_visible(self) -> bool:
        """Check if the bookmark icon is visible (world map still open)."""
        if BOOKMARK_ICON is None:
            return False
        CursorSafety.move_cursor_safe()
        time.sleep(0.3)
        matches = utils.multi_match_scaled(config.capture.frame, BOOKMARK_ICON,
                                    threshold=_TH_ICON)
        return bool(matches)

    def _ensure_closed(self):
        """Make sure the World Map UI is fully dismissed after travel."""
        for attempt in range(5):
            if not self._is_bookmark_icon_visible():
                return
            print(f"[{self.name}] World Map still open (bookmark icon visible), "
                  f"pressing ESC... (attempt {attempt + 1})")
            operational_press('escape', 1, down_time=0.5)
            time.sleep(0.5)
        print(f"[{self.name}] Warning: World Map may still be open after 5 ESC attempts")


# Singleton instance
world_map = WorldMap()
