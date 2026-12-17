"""
World Map Controller
=====================

Controller for the in-game World Map bookmark travel system.

Opens the ESC menu → Adventure → World Map, navigates to the
Bookmark tab, and clicks the first saved bookmark to teleport.

The game closes the World Map by itself when it accepts the travel: in 39
logged trips it stayed open in exactly the 5 that failed. So after Enter the
map is watched, not closed, and a travel counts only once the character is
out of town.
"""

import time

import interception

from src.common import config, debug_shots, utils
from src.common.bot_state import BotState
from src.common.templates import load_template, thresholds
from src.common.ui_interfaces import CursorSafety, DetectionResult, WindowInterface
from src.common.vkeys import operational_click, operational_press, release_all_keys
from src.game import location
from src.game.location import Location

# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
BOOKMARK_ICON = load_template('ui/navigation/bookmark_icon.png')
BOOKMARK_HEADER = load_template('ui/navigation/bookmark_header.png')
MENU_ADVENTURE_HEADER = load_template('ui/menu/adventure_header.png')

# Offsets from Adventure header to World Map button
_WORLD_MAP_Y_OFFSET = 150

# Offset from bookmark header to first bookmark slot
_BOOKMARK_SLOT_Y_OFFSET = 32

# Thresholds
_TH_HEADER = thresholds.WORLD_MAP_HEADER
_TH_ICON = thresholds.DEFAULT

# Timeouts
_BOOKMARK_FIND_TIMEOUT = 10.0
_ENTER_DELAY = 0.25          # double click on the bookmark -> Enter
_ACCEPT_TIMEOUT = 4.0        # Enter -> the game has closed the World Map
_ENTER_REPEATS = 2           # times the bookmark is clicked again in a World Map that stayed open
_TRAVEL_SETTLE = 1.5         # map closed -> the first look
_LEAVE_FIELD = 4.0           # away from town at the start too: the old map may still show this long
_LEAVE_TOWN_TIMEOUT = 8.0    # the town may still show this long after the map has closed
_ARRIVE_TIMEOUT = 30.0       # and a loading screen this long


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
        self.last = {}        # how the last trip went: outcome, clicked, ignored
        self._shots = {}      # name -> frame of the trip under way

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

    def travel_to_bookmark(self, interrupted=lambda: False) -> bool:
        """
        Open the World Map, travel to the first bookmark and check the arrival.

        Args:
            interrupted: called between the steps; True gives the trip up.

        Returns:
            True once the character is out of town after a travel the game
            accepted. False otherwise; ``last`` says how far it got.
        """
        print("Traveling to bookmark...")
        self.last = {'outcome': 'map not opened', 'clicked': False, 'ignored': 0}
        self._shots = {}
        release_all_keys()   # a held attack swallows the ESC that opens the MENU
        arrived = self._travel(interrupted)
        if interrupted():
            self.last['outcome'] = 'interrupted'
            arrived = False
        if not arrived:
            self._close_if_open()
            self._keep_evidence()
        return arrived

    def _travel(self, interrupted) -> bool:
        if not self._open_bookmark_tab():
            print("[!] Could not open World Map bookmark tab. Aborting travel.")
            return False
        while not interrupted():
            if not self._click_bookmark():
                print("[!] Lost bookmark header. Aborting travel.")
                self.last['outcome'] = 'bookmark not found'
                return False
            if self._map_closes(interrupted):
                return self._arrived(interrupted)
            self.last['ignored'] += 1
            print(f"[{self.name}] The game did not react to the bookmark ({self.last['ignored']}x)")
            if self.last['ignored'] > _ENTER_REPEATS:
                self.last['outcome'] = 'travel ignored by the game'
                return False
        return False

    def _click_bookmark(self) -> bool:
        """Double click the first bookmark and confirm with Enter. False if the list is not on screen."""
        # BOOKMARK_HEADER (not BOOKMARK_ICON): the header sits directly above
        # the bookmark list, so the offset to the first slot is small and
        # stable. The icon is the tab at the top of the world map.
        header = self.detect_template(BOOKMARK_HEADER, threshold=_TH_HEADER)
        if not header.found or header.position is None:
            return False
        window = config.capture.window
        _, slot_offset_y = utils.scale_offset(0, _BOOKMARK_SLOT_Y_OFFSET)
        interception.move_to((round(header.position[0] + window['left']),
                              round(header.position[1] + window['top'] + slot_offset_y)))
        interception.left_click(2)
        time.sleep(_ENTER_DELAY)
        self._shots['1_before_enter'] = config.capture.frame
        operational_press('enter', 1, down_time=0.5)
        self.last['clicked'] = True
        return True

    def _map_closes(self, interrupted) -> bool:
        """True once the World Map has gone by itself: the game accepted the travel. Presses nothing."""
        deadline = time.perf_counter() + _ACCEPT_TIMEOUT
        while time.perf_counter() < deadline and not interrupted():
            if not self._is_bookmark_icon_visible():
                self._shots['2_map_closed'] = config.capture.frame
                return True
        self._shots['2_map_still_open'] = config.capture.frame
        return False

    def _arrived(self, interrupted) -> bool:
        """True once the character is away from town; a slow loading screen is waited for."""
        time.sleep(_TRAVEL_SETTLE)
        started = time.perf_counter()
        under_way = False                # seen in town or loading since the map closed: AWAY is the new map then
        while not interrupted():
            here = location.where()
            waited = time.perf_counter() - started
            under_way = under_way or here in (Location.TOWN, Location.LOADING)
            if here is Location.AWAY and (under_way or waited >= _LEAVE_FIELD):
                self.last['outcome'] = 'arrived'
                return True
            if here is Location.TOWN and waited >= _LEAVE_TOWN_TIMEOUT:
                print(f"[{self.name}] Still in town: the game did not travel to the bookmark")
                self.last['outcome'] = 'still in town'
                return False
            if waited >= _ARRIVE_TIMEOUT:
                self.last['outcome'] = self._unclear_outcome(here)
                print(f"[{self.name}] After {_ARRIVE_TIMEOUT:.0f} s: {self.last['outcome']}")
                return self.last['outcome'].startswith('arrived')
        return False

    @staticmethod
    def _unclear_outcome(here) -> str:
        """No clear arrival in time: a window over the menu icon must not repeat a good trip, so the minimap decides."""
        if here is Location.LOADING:
            return 'still loading'
        if config.capture.minimap_is_saved_one() is False:
            return 'screen unclear, another map'
        return 'arrived, screen unclear'

    def _keep_evidence(self):
        """The trip's pictures, for the next time one fails."""
        self._shots['3_end'] = config.capture.frame
        for name, frame in self._shots.items():
            if frame is not None:
                debug_shots.save('travel', name, frame, quiet=True)
        print(f"[{self.name}] Trip failed: {self.last['outcome']} (pictures in logs/debug/travel)")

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

    def _is_bookmark_icon_visible(self) -> bool:
        """Check if the bookmark icon is visible (world map still open)."""
        if BOOKMARK_ICON is None:
            return False
        CursorSafety.move_cursor_safe()
        time.sleep(0.3)
        matches = utils.multi_match_scaled(config.capture.frame, BOOKMARK_ICON,
                                    threshold=_TH_ICON)
        return bool(matches)

    def _close_if_open(self):
        """ESC while the World Map is seen open, and only then: on a clear screen ESC opens the game MENU."""
        for _attempt in range(5):
            if not self._is_bookmark_icon_visible():
                return
            operational_press('escape', 1, down_time=0.5)
            time.sleep(0.5)
        print(f"[{self.name}] Warning: World Map may still be open after 5 ESC attempts")


# Singleton instance
world_map = WorldMap()
