"""
Cash Shop Window Implementation
================================

Window interface for the in-game Cash Shop.
Handles entering, navigating tabs, managing pets (store/retrieve),
and exiting the cash shop.

The Cash Shop is opened via the game's ESC menu → Cash Shop button,
which triggers a loading screen transition into a separate UI.
Exiting also triggers a loading screen back to the game world.

Screenshots reference:
    - Main view: Banner carousel, item grid, bottom nav tabs
      (Main, Maple Points, Special, Boosts, Beauty, Deco, Functional, Cart, Cash Storage, VIP)
    - Cash Storage view: Top panel = Cash Storage grid, bottom panel = Inventory
      with sub-tabs (Equip, Use, Set-Up, Etc, Cash, Deco). "Move to Cash Storage" /
      "Move to Inventory" buttons. Bottom-right has "Cash Storage" button.
"""

import time
import cv2
from typing import List, Optional

import interception

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep, wait_with_timeout
from src.common.templates import load_template, thresholds
from src.common.vkeys import operational_click, operational_press, release_all_keys, press
from src.common.bot_state import BotState
from src.gui.windows import (
    WindowInterface,
    WindowState,
    GameContext,
    DetectionResult,
    CursorSafety,
)


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
# The ESC-menu "Cash Shop" button that opens the cash shop
MENU_CS_TEMPLATE = load_template('menu_cs.png')

# In the cash shop: bottom-nav "Cash Storage" tab button
CASH_STORAGE_BUTTON = load_template('menu_cash_storage.png')

# Cash storage view header (top panel)
CASH_STORAGE_HEADER = load_template('cash_storage_header.png')

# Inventory header inside cash storage view
CASH_INVENTORY_HEADER = load_template('inventory_header.png')

# Inventory "Cash" sub-tab inside inventory
INVENTORY_WINDOW_CASH = load_template('inventory_window_cash.png')

# Inventory expand arrow
INVENTORY_EXPAND = load_template('inventory_expand.png')

# Equip menu button (from ESC menu)
MENU_EQUIP_TEMPLATE = load_template('menu_equip.png')

# Pet tab icon (unselected state)
PET_UNSELECTED_TEMPLATE = load_template('pet_unselected.png')

# Inventory button (from ESC menu)
MENU_INVENTORY_TEMPLATE = load_template('menu_inventory.png')

# Menu icon (back in the game world — confirms we left the cash shop)
MENU_ICON = load_template('ui/game/quickslot/menu_icon.png')

# Exit cash storage confirmation button (if exists)
EXIT_CS_BUTTON = load_template('exit_cash_storage_button.png')

# Thresholds
_TH_MENU = 0.80        # ESC-menu buttons
_TH_TAB = 0.85         # Cash shop tab buttons
_TH_HEADER = 0.80      # Panel headers
_TH_ICON = thresholds.MENU_ICON

# How long to wait between server-sided interactions (mouse move, click)
_SERVER_DELAY = 1.2     # Base delay for server-registered interactions
_CLICK_DELAY = 0.8      # Delay between sequential clicks in a grid
_MOVE_DELAY = 0.6       # Delay after moving cursor before clicking
_TRANSITION_DELAY = 3.0  # Delay for screen transitions (entering/exiting cash shop)


class CashShopWindow(WindowInterface):
    """
    Controller for the in-game Cash Shop window.

    Handles:
    - Entering the cash shop from the game world (ESC menu → Cash Shop)
    - Navigating to the Cash Storage tab
    - Storing pets into cash storage
    - Retrieving pets from cash storage
    - Exiting the cash shop back to the game world
    - Equipping / unequipping pets via the equipment menu

    All interactions use generous delays because the cash shop UI is
    server-sided and inputs take noticeable time to register.
    """

    def __init__(self):
        super().__init__(name="CashShop")

    # ------------------------------------------------------------------
    # WindowInterface ABC Implementation
    # ------------------------------------------------------------------

    def get_valid_contexts(self) -> List[GameContext]:
        """Cash shop can be entered from town."""
        return [GameContext.IN_GAME_TOWN]

    def _detect_open(self) -> DetectionResult:
        """
        Detect if we are inside the cash shop.

        Looks for the Cash Storage button in the bottom nav bar,
        which is always visible while in the cash shop.
        """
        result = self.detect_template(
            CASH_STORAGE_BUTTON,
            threshold=_TH_TAB,
            move_cursor_safe=True,
        )
        return result

    def _do_open(self) -> bool:
        """
        Open the cash shop via ESC menu → Cash Shop button.

        Returns True if the open action was performed (does not verify).
        """
        release_all_keys()
        adaptive_sleep(timing.get('frame_stabilize'))

        # Press ESC to bring up the game menu
        operational_press('esc', 1, down_time=0.5)
        time.sleep(_SERVER_DELAY)

        # Find and click the Cash Shop button in the ESC menu
        if not self._find_and_click(MENU_CS_TEMPLATE, _TH_MENU, label="Cash Shop menu button"):
            return False

        time.sleep(_SERVER_DELAY)

        # Find and click the deeper Cash Storage button if it appears
        # (some versions show a sub-menu)
        cash_storage = self._detect(CASH_STORAGE_BUTTON, _TH_TAB)
        if cash_storage.found:
            # Already inside cash shop
            return True

        # Wait for black screen transition into the cash shop
        if not self._wait_for_transition_in():
            print(f"[{self.name}] Transition into cash shop timed out")
            return False

        return True

    def _do_close(self) -> bool:
        """
        Exit the cash shop back to the game world.

        Presses ESC and confirms the exit dialog, then waits for
        the loading screen transition.
        """
        release_all_keys()
        adaptive_sleep(timing.get('frame_stabilize'))

        # Press ESC to trigger the exit dialog
        operational_press('esc', 1, down_time=0.5)
        time.sleep(_SERVER_DELAY)

        # Press Enter to confirm exit
        operational_press('enter', 1, down_time=0.5)
        time.sleep(_TRANSITION_DELAY)

        return True

    # ------------------------------------------------------------------
    # Public API — Pet Storage
    # ------------------------------------------------------------------

    def store_pets(self) -> bool:
        """
        Full pet storage sequence:
        1. Unequip pets from character
        2. Enter cash shop
        3. Navigate to Cash Storage tab
        4. Move pets from inventory to cash storage
        5. Exit cash shop
        6. Wait for return to game world

        Returns True if the full sequence completed successfully.
        """
        print(f"[{self.name}] Starting pet storage sequence")

        # Set state
        prev_state = config.state_manager.state
        config.state_manager.set_state(BotState.CASH_SHOP)

        try:
            # Step 1: Unequip pets in the game world
            self._unequip_pets()

            # Step 2: Enter cash shop
            if not self._enter_cash_shop():
                self._abort("Failed to enter cash shop", prev_state)
                return False

            # Step 3: Navigate to Cash Storage tab
            if not self._navigate_to_cash_storage():
                self._abort("Failed to navigate to Cash Storage", prev_state)
                return False

            # Step 4: Store items
            if not self._store_items_in_cash_storage():
                self._abort("Failed to store items", prev_state)
                return False

            # Step 5: Exit cash shop
            if not self._exit_cash_shop():
                self._abort("Failed to exit cash shop", prev_state)
                return False

            print(f"[{self.name}] Pet storage completed successfully")
            self._restore_state(prev_state)
            return True

        except Exception as e:
            print(f"[{self.name}] Error during pet storage: {e}")
            self._abort(str(e), prev_state)
            return False

    def retrieve_pets(self) -> bool:
        """
        Full pet retrieval sequence:
        1. Enter cash shop
        2. Navigate to Cash Storage tab
        3. Move pets from cash storage to inventory
        4. Exit cash shop
        5. Equip pets on character

        Returns True if the full sequence completed successfully.
        """
        print(f"[{self.name}] Starting pet retrieval sequence")

        prev_state = config.state_manager.state
        config.state_manager.set_state(BotState.CASH_SHOP)

        try:
            # Step 1: Enter cash shop
            if not self._enter_cash_shop():
                self._abort("Failed to enter cash shop", prev_state)
                return False

            # Step 2: Navigate to Cash Storage tab
            if not self._navigate_to_cash_storage():
                self._abort("Failed to navigate to Cash Storage", prev_state)
                return False

            # Step 3: Retrieve items
            if not self._retrieve_items_from_cash_storage():
                self._abort("Failed to retrieve items", prev_state)
                return False

            # Step 4: Exit cash shop
            if not self._exit_cash_shop():
                self._abort("Failed to exit cash shop", prev_state)
                return False

            # Step 5: Equip pets in the game world
            self._equip_pets()

            print(f"[{self.name}] Pet retrieval completed successfully")
            self._restore_state(prev_state)
            return True

        except Exception as e:
            print(f"[{self.name}] Error during pet retrieval: {e}")
            self._abort(str(e), prev_state)
            return False

    # ------------------------------------------------------------------
    # Internal — Cash Shop Navigation
    # ------------------------------------------------------------------

    def _enter_cash_shop(self) -> bool:
        """Enter the cash shop from the game world."""
        print(f"[{self.name}] Entering cash shop...")
        release_all_keys()
        time.sleep(0.5)

        # Press ESC to open game menu
        operational_press('esc', 1, down_time=0.5)
        time.sleep(_SERVER_DELAY)

        # Find and click "Cash Shop" button in the menu
        if not self._find_and_click(MENU_CS_TEMPLATE, _TH_MENU, label="Cash Shop menu button"):
            print(f"[{self.name}] Could not find Cash Shop button in ESC menu")
            return False

        time.sleep(_SERVER_DELAY)

        # Wait for the transition into the cash shop
        if not self._wait_for_transition_in():
            print(f"[{self.name}] Failed waiting for cash shop to load")
            return False

        print(f"[{self.name}] Entered cash shop")
        return True

    def _navigate_to_cash_storage(self) -> bool:
        """Navigate to the Cash Storage tab in the cash shop."""
        print(f"[{self.name}] Navigating to Cash Storage tab...")

        # Wait for the cash shop to be fully loaded by confirming
        # the Cash Storage button is visible in the bottom nav
        if not self._wait_for_element(CASH_STORAGE_BUTTON, _TH_TAB, timeout=10,
                                       label="Cash Storage tab"):
            return False

        # Click the Cash Storage tab
        if not self._find_and_click(CASH_STORAGE_BUTTON, _TH_TAB,
                                     label="Cash Storage tab"):
            return False

        time.sleep(_TRANSITION_DELAY)

        # Confirm Cash Storage view loaded by checking for the header
        if not self._wait_for_element(CASH_STORAGE_HEADER, _TH_HEADER, timeout=10,
                                       label="Cash Storage header"):
            print(f"[{self.name}] Cash Storage view did not load")
            return False

        print(f"[{self.name}] Cash Storage tab active")
        return True

    def _exit_cash_shop(self) -> bool:
        """Exit the cash shop and return to the game world."""
        print(f"[{self.name}] Exiting cash shop...")
        release_all_keys()
        time.sleep(0.5)

        # Press ESC to trigger exit dialog
        operational_press('esc', 1, down_time=0.5)
        time.sleep(_SERVER_DELAY)

        # Press Enter to confirm exit
        operational_press('enter', 1, down_time=0.5)
        time.sleep(_SERVER_DELAY)

        # Wait for the transition out (black screen → game world)
        if not self._wait_for_transition_out():
            # Retry once — sometimes the first ESC closes a sub-panel
            print(f"[{self.name}] First exit attempt may have closed a sub-panel, retrying...")
            operational_press('esc', 1, down_time=0.5)
            time.sleep(_SERVER_DELAY)
            operational_press('enter', 1, down_time=0.5)
            time.sleep(_SERVER_DELAY)
            if not self._wait_for_transition_out():
                print(f"[{self.name}] Failed to exit cash shop")
                return False

        print(f"[{self.name}] Returned to game world")
        return True

    # ------------------------------------------------------------------
    # Internal — Pet Equipment (in game world, outside cash shop)
    # ------------------------------------------------------------------

    def _unequip_pets(self):
        """Unequip pets using the equip menu."""
        print(f"[{self.name}] Unequipping pets...")
        time.sleep(1)

        # Open equip menu via ESC menu
        if not self._open_esc_menu_and_click(MENU_EQUIP_TEMPLATE, _TH_MENU,
                                              label="Equip menu"):
            print(f"[{self.name}] Could not open equip menu for unequipping")
            return

        time.sleep(_TRANSITION_DELAY)

        # Find the pet tab (unselected icon in the equip window)
        if not self._wait_for_element(PET_UNSELECTED_TEMPLATE, _TH_MENU, timeout=10,
                                       label="Pet tab"):
            print(f"[{self.name}] Could not find pet tab")
            operational_press('esc', 1, down_time=0.5)
            return

        # Click the pet tab
        pet_pos = self._detect(PET_UNSELECTED_TEMPLATE, _TH_MENU)
        if not pet_pos.found or pet_pos.position is None:
            operational_press('esc', 1, down_time=0.5)
            return

        target = self._to_screen(pet_pos.position)
        operational_click(target, button='left')
        time.sleep(_SERVER_DELAY)

        # Double-click pet slots to unequip them
        # Pets appear in a row below and to the left of the tab icon
        num_pets = self._get_num_pets()
        for i in range(num_pets):
            x_offset = -205 + (i * 100)
            pet_target = (target[0] + x_offset, target[1] + 95)
            interception.move_to(pet_target[0], pet_target[1])
            time.sleep(_MOVE_DELAY)
            interception.left_click(2)
            time.sleep(_CLICK_DELAY)

        # Close equip menu
        print(f"[{self.name}] Pets unequipped")
        operational_press('esc', 1, down_time=0.5)
        time.sleep(_SERVER_DELAY)

    def _equip_pets(self):
        """Equip pets from inventory Cash tab."""
        print(f"[{self.name}] Equipping pets...")
        time.sleep(1)

        # Open inventory via ESC menu
        if not self._open_esc_menu_and_click(MENU_INVENTORY_TEMPLATE, _TH_MENU,
                                              label="Inventory"):
            print(f"[{self.name}] Could not open inventory")
            return

        time.sleep(_TRANSITION_DELAY)

        # Click expand button to show all tabs
        if not self._wait_for_element(INVENTORY_EXPAND, _TH_MENU, timeout=5,
                                       label="Inventory expand"):
            print(f"[{self.name}] Could not find inventory expand")
            operational_press('esc', 1, down_time=0.5)
            return

        self._find_and_click(INVENTORY_EXPAND, _TH_MENU, label="Inventory expand")
        time.sleep(_TRANSITION_DELAY)

        # Click Cash tab
        cash_tab = self._detect(INVENTORY_WINDOW_CASH, _TH_MENU)
        if not cash_tab.found or cash_tab.position is None:
            print(f"[{self.name}] Could not find Cash tab in inventory")
            operational_press('esc', 1, down_time=0.5)
            return

        cash_target = self._to_screen(cash_tab.position)
        operational_click(cash_target, button='left')
        time.sleep(_SERVER_DELAY)

        # Double-click pets in the inventory grid
        # Pets are after twin coupons in a 4-column grid
        twin_coupons = self._get_twin_coupons()
        col_spacing = 50
        row_spacing = 50
        grid_width = 4
        base_x = cash_target[0] - 548
        base_y = cash_target[1] + 75

        num_pets = self._get_num_pets()
        for i in range(num_pets):
            slot_index = twin_coupons + i
            row = slot_index // grid_width
            col = slot_index % grid_width
            x_pos = base_x + (col * col_spacing)
            y_pos = base_y + (row * row_spacing)
            interception.move_to(x_pos, y_pos)
            time.sleep(_MOVE_DELAY)
            interception.left_click(2)
            time.sleep(2.3)  # Pet equip animation is slow

        print(f"[{self.name}] Pets equipped")
        operational_press('esc', 1, down_time=0.5)
        time.sleep(_SERVER_DELAY)

    # ------------------------------------------------------------------
    # Internal — Cash Storage Item Transfer
    # ------------------------------------------------------------------

    def _store_items_in_cash_storage(self) -> bool:
        """
        Store pets (+ twin coupons) from inventory into cash storage.

        Layout (from screenshots):
        - CASH STORAGE panel is on top with grid
        - INVENTORY panel is on the bottom
        - "Move to Cash Storage" button is in the inventory panel header
        - Inventory sub-tabs: Equip, Use, Set-Up, Etc, Cash, Deco

        We need to:
        1. Click the "Cash" sub-tab in inventory
        2. Select pets (and twin coupons) from the inventory grid
        3. Click "Move to Cash Storage" to transfer
        """
        print(f"[{self.name}] Storing items in cash storage...")

        # Find inventory header as anchor point
        inv_header = self._detect(CASH_INVENTORY_HEADER, _TH_HEADER)
        if not inv_header.found or inv_header.position is None:
            # Try waiting for it
            if not self._wait_for_element(CASH_INVENTORY_HEADER, _TH_HEADER,
                                           timeout=10, label="Inventory header"):
                return False
            inv_header = self._detect(CASH_INVENTORY_HEADER, _TH_HEADER)
            if not inv_header.found or inv_header.position is None:
                return False

        target = self._to_screen(inv_header.position)

        # Click "Deco" sub-tab (rightmost tab) — position relative to header
        # From the screenshot: tabs are BELOW the inventory header
        # The "Cash" tab area is approximately at header_x + 275, header_y + 25
        deco_tab_pos = (target[0] + 275, target[1] + 25)
        interception.move_to(deco_tab_pos[0], deco_tab_pos[1])
        time.sleep(_MOVE_DELAY)
        interception.left_click(1)
        time.sleep(_SERVER_DELAY)

        # Click "Cash" sub-tab — it's to the left of Deco
        cash_tab_pos = (target[0], target[1] + 75)
        interception.move_to(cash_tab_pos[0], cash_tab_pos[1])
        time.sleep(_MOVE_DELAY)
        interception.left_click(1)
        time.sleep(_SERVER_DELAY)

        # Select items in the inventory grid (4-column layout)
        twin_coupons = self._get_twin_coupons()
        num_pets = self._get_num_pets()
        total_items = twin_coupons + num_pets
        grid_width = 4
        col_spacing = 45
        row_spacing = 45
        base_x = target[0]
        base_y = target[1] + 120

        for i in range(total_items):
            row = i // grid_width
            col = i % grid_width
            x_pos = base_x + (col * col_spacing)
            y_pos = base_y + (row * row_spacing)
            interception.move_to(x_pos, y_pos)
            time.sleep(0.2)
            interception.left_click(1)
            time.sleep(_CLICK_DELAY)

        time.sleep(_SERVER_DELAY)

        # Click "Move to Cash Storage" button
        # From the screenshot this is approximately at header_x + 125, header_y + 65
        store_button_pos = (target[0] + 125, target[1] + 65)
        interception.move_to(store_button_pos[0], store_button_pos[1])
        time.sleep(_MOVE_DELAY)
        interception.left_click(1)
        time.sleep(_TRANSITION_DELAY + 2)  # Server needs time to process the transfer

        print(f"[{self.name}] Items stored in cash storage")
        return True

    def _retrieve_items_from_cash_storage(self) -> bool:
        """
        Retrieve pets (+ twin coupons) from cash storage to inventory.

        Layout (from screenshots):
        - CASH STORAGE panel on top with items in grid
        - "Move to Inventory" button is in the cash storage panel header
        """
        print(f"[{self.name}] Retrieving items from cash storage...")

        # Find cash storage header as anchor
        storage_header = self._detect(CASH_STORAGE_HEADER, _TH_HEADER)
        if not storage_header.found or storage_header.position is None:
            if not self._wait_for_element(CASH_STORAGE_HEADER, _TH_HEADER,
                                           timeout=10, label="Cash Storage header"):
                return False
            storage_header = self._detect(CASH_STORAGE_HEADER, _TH_HEADER)
            if not storage_header.found or storage_header.position is None:
                return False

        target = self._to_screen(storage_header.position)

        # Click "Cash" filter in storage (similar to Deco position)
        cash_filter_pos = (target[0] + 675, target[1] + 30)
        interception.move_to(cash_filter_pos[0], cash_filter_pos[1])
        time.sleep(_MOVE_DELAY)
        interception.left_click(1)
        time.sleep(_SERVER_DELAY)

        # Click the filter tab for correct category
        filter_tab_pos = (target[0], target[1] + 75)
        interception.move_to(filter_tab_pos[0], filter_tab_pos[1])
        time.sleep(_MOVE_DELAY)
        interception.left_click(1)
        time.sleep(_SERVER_DELAY)

        # Select items in the storage grid (full-length single row)
        twin_coupons = self._get_twin_coupons()
        num_pets = self._get_num_pets()
        total_items = twin_coupons + num_pets
        col_spacing = 50
        base_x = target[0] - 15
        base_y = target[1] + 125

        for i in range(total_items):
            x_pos = base_x + (i * col_spacing)
            y_pos = base_y
            interception.move_to(x_pos, y_pos)
            time.sleep(0.2)
            interception.left_click(1)
            time.sleep(_CLICK_DELAY)

        time.sleep(_SERVER_DELAY)

        # Click "Move to Inventory" button
        move_button_pos = (target[0] + 100, target[1] + 65)
        interception.move_to(move_button_pos[0], move_button_pos[1])
        time.sleep(_MOVE_DELAY)
        interception.left_click(1)
        time.sleep(_TRANSITION_DELAY + 2)

        print(f"[{self.name}] Items retrieved from cash storage")
        return True

    # ------------------------------------------------------------------
    # Internal — Transitions
    # ------------------------------------------------------------------

    def _wait_for_transition_in(self, timeout: float = 20) -> bool:
        """
        Wait for the transition into the cash shop.

        Sequence: game world → black screen → cash shop loaded.
        Confirms cash shop is loaded by detecting the Cash Storage tab.
        """
        # Lazy import to avoid circular dependency (notifier imports cash_shop_window)
        from src.modules.notifier import is_black_screen, wait_black_screen

        start = time.time()

        # Phase 1: Wait for black screen to appear (transition starting)
        print(f"[{self.name}] Waiting for loading screen...")
        appear_timeout = min(timeout * 0.4, 8)
        saw_black = wait_with_timeout(
            lambda: is_black_screen(threshold=0.5),
            appear_timeout,
            timing.get('frame_stabilize'),
        )

        if not saw_black:
            # Maybe we're already in the cash shop (no black screen)
            if self._detect(CASH_STORAGE_BUTTON, _TH_TAB).found:
                return True
            print(f"[{self.name}] No loading screen detected")
            return False

        # Phase 2: Wait for black screen to clear
        remaining = max(timeout - (time.time() - start), 5)
        if not wait_black_screen(timeout=remaining):
            print(f"[{self.name}] Loading screen did not clear")
            return False

        # Phase 3: Wait for cash shop elements to appear
        remaining = max(timeout - (time.time() - start), 5)
        if not self._wait_for_element(CASH_STORAGE_BUTTON, _TH_TAB,
                                       timeout=remaining, label="Cash Shop UI"):
            return False

        time.sleep(_SERVER_DELAY)  # Extra settle time for server-sided UI
        return True

    def _wait_for_transition_out(self, timeout: float = 20) -> bool:
        """
        Wait for the transition out of the cash shop.

        Sequence: cash shop → black screen → game world loaded.
        Confirms return by detecting the menu icon or by the
        cash shop elements disappearing.
        """
        # Lazy import to avoid circular dependency (notifier imports cash_shop_window)
        from src.modules.notifier import is_black_screen, wait_black_screen

        start = time.time()

        # Phase 1: Wait for black screen (transition starting)
        appear_timeout = min(timeout * 0.4, 8)
        saw_black = wait_with_timeout(
            lambda: is_black_screen(threshold=0.5),
            appear_timeout,
            timing.get('frame_stabilize'),
        )

        if not saw_black:
            # Check if we're already back in the game (no black screen)
            if not self._detect(CASH_STORAGE_BUTTON, _TH_TAB).found:
                return True
            print(f"[{self.name}] Exit transition not detected")
            return False

        # Phase 2: Wait for black screen to clear
        remaining = max(timeout - (time.time() - start), 5)
        if not wait_black_screen(timeout=remaining):
            print(f"[{self.name}] Exit loading screen did not clear")
            return False

        # Phase 3: Wait for menu icon (game world loaded)
        remaining = max(timeout - (time.time() - start), 8)
        if not self._wait_for_menu_icon(timeout=remaining):
            # Not critical — might still be in game but icon hidden
            print(f"[{self.name}] Menu icon not found after exit, proceeding anyway")

        time.sleep(_SERVER_DELAY)
        return True

    def _wait_for_menu_icon(self, timeout: float = 10) -> bool:
        """Wait for the game world menu icon to appear."""
        CursorSafety.move_cursor_safe()

        def check():
            matches = utils.multi_match(
                config.capture.frame, MENU_ICON, threshold=_TH_ICON
            )
            return bool(matches)

        return wait_with_timeout(check, timeout, timing.get('template_retry_delay'))

    # ------------------------------------------------------------------
    # Internal — Utility Helpers
    # ------------------------------------------------------------------

    def _detect(self, template, threshold: float) -> DetectionResult:
        """Detect a template in the current frame."""
        return self.detect_template(template, threshold=threshold, move_cursor_safe=True)

    def _find_and_click(self, template, threshold: float, label: str = "",
                         retries: int = 3) -> bool:
        """Find a template on screen and click it. Retries on failure."""
        for attempt in range(retries):
            result = self._detect(template, threshold)
            if result.found and result.position is not None:
                target = self._to_screen(result.position)
                operational_click(target, button='left')
                time.sleep(_SERVER_DELAY)
                return True
            if attempt < retries - 1:
                if label:
                    print(f"[{self.name}] {label} not found, retry {attempt + 1}/{retries}")
                time.sleep(_SERVER_DELAY)
        if label:
            print(f"[{self.name}] Could not find {label}")
        return False

    def _wait_for_element(self, template, threshold: float, timeout: float = 10,
                           label: str = "") -> bool:
        """Wait until a template is visible on screen."""
        def check():
            return self._detect(template, threshold).found

        found = wait_with_timeout(check, timeout, _SERVER_DELAY)
        if not found and label:
            print(f"[{self.name}] Timed out waiting for {label}")
        return found

    def _open_esc_menu_and_click(self, template, threshold: float,
                                   label: str = "") -> bool:
        """Press ESC to open the game menu, then find and click a button."""
        for _ in range(3):
            operational_press('esc', 1, down_time=0.5)
            time.sleep(_SERVER_DELAY)

            result = self._detect(template, threshold)
            if result.found and result.position is not None:
                target = self._to_screen(result.position)
                operational_click(target, button='left')
                return True
            time.sleep(0.5)

        if label:
            print(f"[{self.name}] Could not find {label} in ESC menu")
        return False

    def _to_screen(self, frame_pos: tuple) -> tuple:
        """Convert frame-relative position to screen-absolute position."""
        window = config.capture.window
        return (
            round(frame_pos[0] + window['left']),
            round(frame_pos[1] + window['top']),
        )

    def _get_twin_coupons(self) -> int:
        """Get the twin coupons count from GUI settings."""
        try:
            return int(config.gui.settings.pets.pet_settings.get('Twin coupons'))
        except Exception:
            return 0

    def _get_num_pets(self) -> int:
        """Get the number of pets from GUI settings."""
        try:
            return int(config.gui.settings.pets.pet_settings.get('Num pets'))
        except Exception:
            return 3

    def _abort(self, reason: str, prev_state: BotState):
        """Clean up after a failed operation."""
        print(f"[{self.name}] Aborting: {reason}")
        release_all_keys()
        # Try to get back to game world
        try:
            operational_press('esc', 1, down_time=0.5)
            time.sleep(1)
            operational_press('enter', 1, down_time=0.5)
            time.sleep(_TRANSITION_DELAY)
        except Exception:
            pass
        self._restore_state(prev_state)

    def _restore_state(self, prev_state: BotState):
        """Restore bot state, but only if still in CASH_SHOP state."""
        if config.state_manager.state == BotState.CASH_SHOP:
            target = prev_state if prev_state != BotState.CASH_SHOP else BotState.IDLE
            config.state_manager.set_state(target)


# Singleton instance
cash_shop_window = CashShopWindow()
