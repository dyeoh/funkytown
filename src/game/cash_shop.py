"""
Cash Shop Controller
=====================

Controller for the in-game Cash Shop.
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
import numpy as np

from src.common import config, debug_shots, utils
from src.common.bot_state import BotState
from src.common.click_verify import verified_interception_click
from src.common.templates import load_game_asset, load_template, thresholds
from src.common.timing import adaptive_sleep, timing, wait_with_timeout
from src.common.ui_interfaces import CursorSafety, DetectionResult, ScreenInterface
from src.common.vkeys import operational_click, operational_press, release_all_keys
from src.game import buff_bar

# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
# In the cash shop: bottom-nav "Cash Storage" tab button
CASH_STORAGE_BUTTON = load_template('ui/cash_shop/storage_button.png')

# Cash storage view header (top panel)
CASH_STORAGE_HEADER = load_template('ui/cash_shop/storage_header.png')

# Inventory header inside cash storage view
CASH_INVENTORY_HEADER = load_template('ui/inventory/header.png')

# Inventory "Cash" sub-tab inside inventory (WZ sprite)
INVENTORY_WINDOW_CASH = load_game_asset('ui.cash_shop.inventory_cash_tab')

# Inventory expand arrow
INVENTORY_EXPAND = load_template('ui/inventory/expand.png')

# "...pet that you currently have equipped. Are you sure you want to move it to
# the Cash Storage?": second text line and Cancel button of the dialog the game
# opens when a selected pet is still equipped (Maple2 capture, 2026-12-08; the
# move is declined, so the OK button template is no longer used)
EQUIPPED_PET_CONFIRM = load_template('ui/cash_shop/equipped_pet_confirm.png', quiet=True)
EQUIPPED_PET_CANCEL = load_template('ui/cash_shop/equipped_pet_cancel.png', quiet=True)

# Pet tab icon (unselected state) (WZ sprite)
PET_UNSELECTED_TEMPLATE = load_game_asset('ui.cash_shop.pet_unselected')

# Menu icon (back in the game world — confirms we left the cash shop)
MENU_ICON = load_template('ui/game/quickslot/menu_icon.png')

# Thresholds
_TH_MENU = thresholds.DEFAULT       # ESC-menu buttons
_TH_TAB = thresholds.CASH_SHOP_TAB  # Cash shop tab buttons
_TH_HEADER = thresholds.DEFAULT     # Panel headers
_TH_ICON = thresholds.MENU_ICON

# Where to park the cursor before matching: clear of every cash shop template
# (top-left covers the CASH STORAGE header; the nav buttons are bottom-right).
CURSOR_PARK = 'bottom_left'

# How long to wait between server-sided interactions (mouse move, click)
# Cash Shop is entirely server-sided — generous delays prevent missed inputs
_SERVER_DELAY = 1.5     # Base delay for server-registered interactions
ENTER_BLACK_APPEAR_S = 8.0  # after the Cash Shop click, the loading screen shows within this
# The loading screen on the way in. First entry of a swap: 9-16 s on both VMs,
# and twice 25 s or more on Maple2 (2026-12-09, 2026-12-12), which the old
# 20 s limit turned into a stopped swap.
ENTER_BLACK_MAX_S = 60.0
LOADING_OVER_LOOKS = 3      # looks in a row without the loading screen before it counts as over
UI_APPEAR_MIN_S = 30.0  # after the loading screen, wait this long for the shop UI
ABORT_BLACK_WAIT_S = 15.0   # an abort on a loading screen waits this long for it to end
ABORT_MENU_LOOK_S = 5.0     # then looks this long for the game world's menu icon
EXIT_MENU_LOOK_S = 5.0      # an exit with no loading screen looks this long for the menu icon
# What an abort finds on screen
STILL_BLACK, GAME_WORLD, IN_SHOP, UNKNOWN = 'still_black', 'game_world', 'in_shop', 'unknown'
UI_WAIT_SHOT_S = 5.0    # debug screenshot interval while waiting for it
_TRANSITION_DELAY = 4.0  # Delay for screen transitions (entering/exiting cash shop)
_CLICK_MAX_WAIT = 4.0   # Max wait for click verification (server response can be slow)
_CLICK_MOVE_DELAY = 0.8  # Delay between cursor move and click (ensures cursor arrives)
_MOVE_CLICK_ATTEMPTS = 3  # "Move to Cash Storage" clicks, each followed by a look for the dialog
_DIALOG_GONE_TIMEOUT = 10.0  # after Cancel, wait this long for the equipped-pet dialog to close
# Pets stored while still equipped keep Esc and Enter from leaving the shop
# (owner, Maple2 2026-12-19), so that dialog is declined: the shop is left
# and the unequip tried once more, this many rounds in all.
PETS_EQUIPPED = 'pets_equipped'
PET_STORE_ROUNDS = 2
STORED, FAILED = 'stored', 'failed'   # how one round of the pet storage ended
MENU_CLOSE_TIMEOUT_S = 4.0   # the game MENU opened to prove no window is left open, then closed
MENU_CLOSE_ATTEMPTS = 2

# Pet slot geometry, in reference-client pixels (1366x768). Pets sit in a row
# below and to the left of the pet tab icon. Scaled via utils.scale_offset().
_PET_ROW_START_X = -205  # X of the first pet, relative to the tab icon
_PET_SLOT_WIDTH = 100    # X spacing between adjacent pet slots
_PET_ROW_Y = 95          # Y of the pet row, relative to the tab icon


def _image_age():
    """How old the capture's latest image is, in words (its clock is the performance counter)."""
    image_time = getattr(config.capture, 'image_time', None)
    if image_time is None:
        return 'of unknown age'
    return f"{time.perf_counter() - image_time:.1f} s old"


class CashShop(ScreenInterface):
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

    VALID_STATES restricts entry to IDLE only — the bot must be in town
    and not actively running a routine.
    """

    VALID_STATES = frozenset({BotState.IDLE})

    def __init__(self):
        super().__init__(name="CashShop")

    # ------------------------------------------------------------------
    # ScreenInterface ABC Implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """
        Detect if we are inside the cash shop (see _in_shop).

        is_active() parks the cursor top-left before this, where it can hide
        the CASH STORAGE header; code that must not miss the Cash Storage
        tab calls _in_shop() itself.
        """
        return self._in_shop()

    def _do_open(self) -> bool:
        """
        Open the cash shop via game menu → Cash Shop button.

        Returns True if the open action was performed (does not verify).
        """
        from src.game.game_menu import game_menu

        release_all_keys()
        adaptive_sleep(timing.get('frame_stabilize'))

        # Click Cash Shop in the game menu
        if not game_menu.click_cash_shop_button():
            return False

        time.sleep(_SERVER_DELAY)

        # Check if we're already inside cash shop
        cash_storage = self._match(CASH_STORAGE_BUTTON, _TH_TAB)
        if cash_storage.found:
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
        1. Close leftover windows, cancel Dark Sight, unequip pets
        2. Enter cash shop
        3. Navigate to Cash Storage tab
        4. Move pets from inventory to cash storage
        5. Exit cash shop
        6. Wait for return to game world

        If the game says a pet is still equipped, the move is declined, the
        shop left and the whole sequence run once more (PET_STORE_ROUNDS).

        Returns True if the full sequence completed successfully.
        """
        print(f"[{self.name}] Starting pet storage sequence")

        if not self._check_state():
            return False

        try:
            for attempt in range(1, PET_STORE_ROUNDS + 1):
                outcome = self._store_pets_once(attempt)
                if outcome != PETS_EQUIPPED:
                    return outcome == STORED
            return False

        except Exception as e:
            print(f"[{self.name}] Error during pet storage: {e}")
            self._abort(str(e))
            return False

    def _store_pets_once(self, attempt: int) -> str:
        """One round of the pet storage: STORED, FAILED (aborted) or PETS_EQUIPPED (shop left, go again)."""
        # Step 1: in the game world (requires IDLE state)
        if not self._prepare_pets():
            return FAILED

        # Step 2: Enter cash shop (requires IDLE for game_menu access)
        if not self._enter_cash_shop():
            self._abort("Failed to enter cash shop")
            return FAILED

        # Now we're inside the cash shop — lock state
        config.state_manager.set_state(BotState.IN_CASH_SHOP)

        # Step 3: Navigate to Cash Storage tab
        if not self._navigate_to_cash_storage():
            self._abort("Failed to navigate to Cash Storage")
            return FAILED

        # Step 4: Store items
        stored = self._store_items_in_cash_storage()
        if stored == PETS_EQUIPPED:
            return self._leave_with_pets_equipped(attempt)
        if not stored:
            self._abort("Failed to store items")
            return FAILED

        # Step 5: Exit cash shop
        if not self._exit_cash_shop():
            self._abort("Failed to exit cash shop")
            return FAILED

        print(f"[{self.name}] Pet storage completed successfully")
        self._restore_state()
        return STORED

    def _prepare_pets(self) -> bool:
        """Step 1: no window left open, Dark Sight cancelled and seen gone, pets unequipped.

        A Shadower can still be hidden: Advanced Dark Sight turns Dark Sight
        on while attacking, and the game ignores the unequip then. A window
        left open over the buff bar hid the icon (Maple2 2026-12-19), so the
        bar is read only once no window is open. False when that cannot be
        confirmed or Dark Sight stays on; no keys then (not _abort, whose
        Esc and Enter are for the shop or an unknown screen).
        """
        if not self._close_leftover_windows():
            print(f"[{self.name}] Stopping before the cash shop: windows may be open over the buff bar")
            return False
        if not buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight'):
            print(f"[{self.name}] Stopping before the cash shop: Dark Sight is still on, "
                  f"the pets cannot be unequipped")
            return False
        self._unequip_pets()
        return True

    def _close_leftover_windows(self) -> bool:
        """Close windows an earlier step left open: Esc until the game MENU opens, then close it.

        The game opens its MENU on Esc only when no other window is open,
        so the MENU showing is the proof that none is (see game_menu).
        """
        from src.game.game_menu import MENU_CHARACTER_HEADER, game_menu

        menu = game_menu.open_and_get_position(MENU_CHARACTER_HEADER, threshold=_TH_HEADER,
                                               label="the game MENU")
        if menu is None:
            print(f"[{self.name}] The game MENU did not open: windows may still be open")
            debug_shots.save('cashshop', 'windows_left_open')
            return False
        if not game_menu.close(timeout=MENU_CLOSE_TIMEOUT_S, max_attempts=MENU_CLOSE_ATTEMPTS):
            print(f"[{self.name}] The game MENU did not close: windows may still be open")
            return False
        return True

    def _leave_with_pets_equipped(self, attempt: int) -> str:
        """A pet was still equipped and the move declined: leave to unequip again, or give up."""
        if attempt >= PET_STORE_ROUNDS:
            print(f"[{self.name}] Pets are still equipped after {attempt} attempts: "
                  f"the unequip did not take, nothing stored")
            self._abort("Pets could not be unequipped")
            return FAILED
        print(f"[{self.name}] Pets are still equipped: the unequip did not take. "
              f"Leaving the shop to unequip them again ({attempt}/{PET_STORE_ROUNDS})")
        if not self._exit_cash_shop():
            self._abort("Failed to exit cash shop")
            return FAILED
        self._restore_state()
        return PETS_EQUIPPED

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

        if not self._check_state():
            return False

        try:
            # Step 1: Enter cash shop (requires IDLE for game_menu access)
            if not self._enter_cash_shop():
                self._abort("Failed to enter cash shop")
                return False

            # Now we're inside the cash shop — lock state
            config.state_manager.set_state(BotState.IN_CASH_SHOP)

            # Step 2: Navigate to Cash Storage tab
            if not self._navigate_to_cash_storage():
                self._abort("Failed to navigate to Cash Storage")
                return False

            # Step 3: Retrieve items
            if not self._retrieve_items_from_cash_storage():
                self._abort("Failed to retrieve items")
                return False

            # Step 4: Exit cash shop
            if not self._exit_cash_shop():
                self._abort("Failed to exit cash shop")
                return False

            # Step 5: Restore state before equipping (we're back in game world)
            self._restore_state()

            # Step 6: Equip pets in the game world
            self._equip_pets()

            print(f"[{self.name}] Pet retrieval completed successfully")
            return True

        except Exception as e:
            print(f"[{self.name}] Error during pet retrieval: {e}")
            self._abort(str(e))
            return False

    # ------------------------------------------------------------------
    # Internal — Cash Shop Navigation
    # ------------------------------------------------------------------

    def _enter_cash_shop(self) -> bool:
        """Enter the cash shop from the game world."""
        from src.game.game_menu import game_menu

        print(f"[{self.name}] Entering cash shop...")
        release_all_keys()
        time.sleep(0.5)

        # Click Cash Shop in the game menu
        if not game_menu.click_cash_shop_button():
            print(f"[{self.name}] Could not find Cash Shop button in menu")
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
            # Retry once — sometimes the first ESC closes a sub-panel. The
            # picture keeps what the first attempt left on screen.
            print(f"[{self.name}] First exit attempt may have closed a sub-panel, retrying...")
            debug_shots.save('cashshop', 'exit_not_left')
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

        # Open equip menu via game menu
        from src.game.game_menu import game_menu
        if not game_menu.click_equip():
            print(f"[{self.name}] Could not open equip menu for unequipping")
            return

        time.sleep(_TRANSITION_DELAY)

        # Find the pet tab (unselected icon in the equip window)
        if not self._wait_for_element(PET_UNSELECTED_TEMPLATE, _TH_MENU, timeout=10,
                                       label="Pet tab"):
            print(f"[{self.name}] Could not find pet tab")
            operational_press('esc', 1, down_time=0.5)
            return

        # Click the pet tab (verified — if this fails, all pet slots miss)
        pet_pos = self._match(PET_UNSELECTED_TEMPLATE, _TH_MENU)
        if not pet_pos.found or pet_pos.position is None:
            operational_press('esc', 1, down_time=0.5)
            return

        target = self._to_screen(pet_pos.position)
        if not verified_interception_click(
            target, clicks=1, max_wait=_CLICK_MAX_WAIT,
            move_delay=_CLICK_MOVE_DELAY, label="Pet tab",
        ):
            print(f"[{self.name}] Pet tab click failed")
            operational_press('esc', 1, down_time=0.5)
            return
        time.sleep(_SERVER_DELAY)

        # Double-click pet slots to unequip them (server-sided)
        # Pets appear in a row below and to the left of the tab icon
        num_pets = self._get_num_pets()
        for i in range(num_pets):
            ref_x = _PET_ROW_START_X + (i * _PET_SLOT_WIDTH)
            offset_x, offset_y = utils.scale_offset(ref_x, _PET_ROW_Y)
            pet_target = (target[0] + offset_x, target[1] + offset_y)
            success = verified_interception_click(
                pet_target, clicks=2, max_wait=_CLICK_MAX_WAIT,
                move_delay=_CLICK_MOVE_DELAY,
                label=f"Unequip pet {i + 1}",
            )
            if not success:
                print(f"[{self.name}] ⚠ Pet {i + 1} may not have unequipped")
            time.sleep(_SERVER_DELAY)

        # Close equip menu. Nothing here shows whether the pets came off; if
        # they did not, the cash shop asks about it (_decline_equipped_pets).
        print(f"[{self.name}] Pet slots double-clicked")
        operational_press('esc', 1, down_time=0.5)
        time.sleep(_SERVER_DELAY)

    def _equip_pets(self):
        """Equip pets from inventory Cash tab."""
        print(f"[{self.name}] Equipping pets...")
        time.sleep(1)

        # Open inventory via game menu
        from src.game.game_menu import game_menu
        if not game_menu.click_inventory():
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

        # Click Cash tab (verified — if this fails, pet grid positions are wrong)
        cash_tab = self._match(INVENTORY_WINDOW_CASH, _TH_MENU)
        if not cash_tab.found or cash_tab.position is None:
            print(f"[{self.name}] Could not find Cash tab in inventory")
            operational_press('esc', 1, down_time=0.5)
            return

        cash_target = self._to_screen(cash_tab.position)
        if not verified_interception_click(
            cash_target, clicks=1, max_wait=_CLICK_MAX_WAIT,
            move_delay=_CLICK_MOVE_DELAY, label="Cash tab",
        ):
            print(f"[{self.name}] Cash tab click failed")
            operational_press('esc', 1, down_time=0.5)
            return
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
            success = verified_interception_click(
                (x_pos, y_pos), clicks=2, max_wait=_CLICK_MAX_WAIT,
                move_delay=_CLICK_MOVE_DELAY,
                label=f"Equip pet {i + 1}",
            )
            if not success:
                print(f"[{self.name}] ⚠ Pet {i + 1} may not have equipped")
            time.sleep(_SERVER_DELAY)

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
        inv_header = self._match(CASH_INVENTORY_HEADER, _TH_HEADER)
        if not inv_header.found or inv_header.position is None:
            # Try waiting for it
            if not self._wait_for_element(CASH_INVENTORY_HEADER, _TH_HEADER,
                                           timeout=10, label="Inventory header"):
                return False
            inv_header = self._match(CASH_INVENTORY_HEADER, _TH_HEADER)
            if not inv_header.found or inv_header.position is None:
                return False

        target = self._to_screen(inv_header.position)

        # Click "Deco" sub-tab (verified — wrong tab = wrong items selected)
        # From the screenshot: tabs are BELOW the inventory header
        deco_tab_pos = (target[0] + 275, target[1] + 25)
        if not verified_interception_click(
            deco_tab_pos, max_wait=_CLICK_MAX_WAIT, move_delay=_CLICK_MOVE_DELAY,
            label="Deco sub-tab",
        ):
            print(f"[{self.name}] Deco tab click failed")
            return False
        time.sleep(_SERVER_DELAY)

        # Click "Cash" sub-tab (verified — it's to the left of Deco)
        cash_tab_pos = (target[0], target[1] + 75)
        if not verified_interception_click(
            cash_tab_pos, max_wait=_CLICK_MAX_WAIT, move_delay=_CLICK_MOVE_DELAY,
            label="Cash sub-tab",
        ):
            print(f"[{self.name}] Cash tab click failed")
            return False
        time.sleep(_SERVER_DELAY)

        # Select items in the inventory grid (full-length single row)
        twin_coupons = self._get_twin_coupons()
        num_pets = self._get_num_pets()
        total_items = twin_coupons + num_pets
        col_spacing = 45
        base_x = target[0]
        base_y = target[1] + 120

        for i in range(total_items):
            x_pos = base_x + (i * col_spacing)
            y_pos = base_y
            verified_interception_click(
                (x_pos, y_pos), max_wait=_CLICK_MAX_WAIT,
                move_delay=_CLICK_MOVE_DELAY,
                label=f"Select item {i + 1}",
            )

        # Click "Move to Cash Storage" button (verified)
        store_button_pos = (target[0] + 125, target[1] + 65)
        moved = self._click_move_to_storage(store_button_pos)
        if moved == PETS_EQUIPPED:
            return PETS_EQUIPPED
        if not moved:
            print(f"[{self.name}] Move to Cash Storage click failed")
            return False
        time.sleep(_SERVER_DELAY)
        time.sleep(_TRANSITION_DELAY)  # Extra wait for server transfer

        print(f"[{self.name}] Items stored in cash storage")
        return True

    def _click_move_to_storage(self, button_pos):
        """Click "Move to Cash Storage"; decline the move if the game says a pet is still equipped.

        With a selected pet still equipped the game opens a confirm dialog
        instead of moving the items. The button itself does not change then,
        so the click reads as not registered, and clicking again under the
        dialog does nothing (Maple2 2026-12-08). So each click is followed by
        a look for the dialog, and a dialog that came late is answered
        before the button is clicked again.

        :return: True (moved), PETS_EQUIPPED (dialog declined and closed) or False.
        """
        for attempt in range(1, _MOVE_CLICK_ATTEMPTS + 1):
            if attempt > 1:
                declined = self._decline_equipped_pets()
                if declined is not None:
                    return self._after_decline(declined)
            moved = verified_interception_click(
                button_pos, max_attempts=1, max_wait=_CLICK_MAX_WAIT,
                move_delay=_CLICK_MOVE_DELAY, label="Move to Cash Storage",
            )
            declined = self._decline_equipped_pets()
            if declined is not None:
                return self._after_decline(declined)
            if moved:
                return True
            print(f"[{self.name}] Move to Cash Storage: no change and no dialog "
                  f"({attempt}/{_MOVE_CLICK_ATTEMPTS})")
        return False

    @staticmethod
    def _after_decline(closed: bool):
        """A declined equipped-pet dialog: PETS_EQUIPPED, or False if it stayed open."""
        if closed:
            return PETS_EQUIPPED
        return False

    def _decline_equipped_pets(self):
        """Click Cancel when the game asks whether to store pets that are still equipped.

        Stored while equipped, the pets keep Esc and Enter from leaving the
        shop (owner, Maple2 2026-12-19), so the move is not confirmed.

        :return: None when there is no dialog, True when it closed after
                 Cancel, False when it stayed open.
        """
        if EQUIPPED_PET_CONFIRM is None or EQUIPPED_PET_CANCEL is None:
            return None
        if not self._match(EQUIPPED_PET_CONFIRM, _TH_HEADER).found:
            return None
        print(f"[{self.name}] Pets are still equipped: the unequip did not take. "
              f"Declining the move in the game's dialog")
        # The unequip before this did not work; the picture shows what was on screen
        debug_shots.save('cashshop', 'equipped_pet_dialog')
        cancel_button = self._match(EQUIPPED_PET_CANCEL, _TH_HEADER)
        if not cancel_button.found or cancel_button.position is None:
            print(f"[{self.name}] Equipped-pet dialog: Cancel button not found")
            return False
        verified_interception_click(
            self._to_screen(cancel_button.position), max_wait=_CLICK_MAX_WAIT,
            move_delay=_CLICK_MOVE_DELAY, label="Equipped pet Cancel",
        )
        closed = wait_with_timeout(
            lambda: not self._match(EQUIPPED_PET_CONFIRM, _TH_HEADER).found,
            _DIALOG_GONE_TIMEOUT, _SERVER_DELAY,
        )
        if not closed:
            print(f"[{self.name}] Equipped-pet dialog is still open after Cancel")
        return closed

    def _retrieve_items_from_cash_storage(self) -> bool:
        """
        Retrieve pets (+ twin coupons) from cash storage to inventory.

        Layout (from screenshots):
        - CASH STORAGE panel on top with items in grid
        - "Move to Inventory" button is in the cash storage panel header
        """
        print(f"[{self.name}] Retrieving items from cash storage...")

        # Find cash storage header as anchor
        storage_header = self._match(CASH_STORAGE_HEADER, _TH_HEADER)
        if not storage_header.found or storage_header.position is None:
            if not self._wait_for_element(CASH_STORAGE_HEADER, _TH_HEADER,
                                           timeout=10, label="Cash Storage header"):
                return False
            storage_header = self._match(CASH_STORAGE_HEADER, _TH_HEADER)
            if not storage_header.found or storage_header.position is None:
                return False

        target = self._to_screen(storage_header.position)

        # Click "Cash" filter in storage (verified — wrong tab = wrong items)
        cash_filter_pos = (target[0] + 675, target[1] + 30)
        if not verified_interception_click(
            cash_filter_pos, max_wait=_CLICK_MAX_WAIT, move_delay=_CLICK_MOVE_DELAY,
            label="Cash filter tab",
        ):
            print(f"[{self.name}] Cash filter click failed")
            return False
        time.sleep(_SERVER_DELAY)

        # Click the filter tab for correct category (verified)
        filter_tab_pos = (target[0], target[1] + 75)
        if not verified_interception_click(
            filter_tab_pos, max_wait=_CLICK_MAX_WAIT, move_delay=_CLICK_MOVE_DELAY,
            label="Category filter tab",
        ):
            print(f"[{self.name}] Category filter click failed")
            return False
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
            verified_interception_click(
                (x_pos, y_pos), max_wait=_CLICK_MAX_WAIT,
                move_delay=_CLICK_MOVE_DELAY,
                label=f"Select item {i + 1}",
            )

        # Click "Move to Inventory" button (verified)
        move_button_pos = (target[0] + 100, target[1] + 65)
        if not verified_interception_click(
            move_button_pos, max_wait=_CLICK_MAX_WAIT, move_delay=_CLICK_MOVE_DELAY,
            label="Move to Inventory",
        ):
            print(f"[{self.name}] Move to Inventory click failed")
            return False
        time.sleep(_SERVER_DELAY)
        time.sleep(_TRANSITION_DELAY)  # Extra wait for server transfer

        print(f"[{self.name}] Items retrieved from cash storage")
        return True

    # ------------------------------------------------------------------
    # Internal — Transitions
    # ------------------------------------------------------------------

    def _wait_for_transition_in(self) -> bool:
        """
        Wait for the transition into the cash shop.

        Sequence: game world → black screen → cash shop loaded.
        Confirms cash shop is loaded by detecting the Cash Storage tab.
        """
        # Lazy import to avoid circular dependency (notifier imports cash_shop)
        from src.modules.notifier import is_black_screen

        start = time.time()

        # Phase 1: Wait for black screen to appear (transition starting)
        print(f"[{self.name}] Waiting for loading screen...")
        saw_black = wait_with_timeout(
            lambda: is_black_screen(threshold=0.5, require_flat=True),
            ENTER_BLACK_APPEAR_S,
            timing.get('frame_stabilize'),
        )

        if not saw_black:
            # Maybe we're already in the cash shop (no black screen)
            if self._match(CASH_STORAGE_BUTTON, _TH_TAB).found:
                return True
            print(f"[{self.name}] No loading screen detected")
            return False

        # Phase 2: Wait for the loading screen to end (the shop's own page may be dark in places)
        black_at = time.time()
        if not self._wait_loading_screen_over(ENTER_BLACK_MAX_S):
            print(f"[{self.name}] Loading screen did not clear")
            self._log_black_evidence(black_at - start, time.time() - black_at)
            return False

        # Phase 3: Wait for cash shop elements to appear. Loading after the
        # black screen can be slow (the midnight reset took longer than the
        # old 5-10 s); screenshots while waiting show what is in the way.
        if not self._wait_for_storage_button(UI_APPEAR_MIN_S):
            debug_shots.save('cashshop', 'enter_ui_missing')
            return False

        time.sleep(_SERVER_DELAY)  # Extra settle time for server-sided UI
        return True

    def _wait_for_transition_out(self, timeout: float = 20) -> bool:
        """
        Wait for the transition out of the cash shop.

        Sequence: cash shop → black screen → game world loaded.
        Without a loading screen the return counts only when the game
        world's menu icon is seen (_left_without_loading_screen).
        """
        # Lazy import to avoid circular dependency (notifier imports cash_shop)
        from src.modules.notifier import is_black_screen, wait_black_screen

        start = time.time()

        # Phase 1: Wait for black screen (transition starting)
        appear_timeout = min(timeout * 0.4, 8)
        saw_black = wait_with_timeout(
            lambda: is_black_screen(threshold=0.5, require_flat=True),
            appear_timeout,
            timing.get('frame_stabilize'),
        )

        if not saw_black:
            return self._left_without_loading_screen()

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

    def _left_without_loading_screen(self) -> bool:
        """No loading screen came after Esc and Enter: left only if the game world's menu icon shows.

        A missing Cash Storage button is no proof: on its own tab it is drawn
        selected and does not match, and the game was still in the shop
        when that was taken for an exit (Maple2 2026-12-19).
        """
        if self._in_shop().found:
            print(f"[{self.name}] Exit transition not detected, still in the cash shop")
            return False
        if self._wait_for_menu_icon(timeout=EXIT_MENU_LOOK_S):
            return True
        print(f"[{self.name}] Exit transition not detected, and no menu icon")
        return False

    def _in_shop(self) -> DetectionResult:
        """The cash shop on screen: its Cash Storage button, or on the Cash Storage tab its header.

        The button is drawn in its selected look while its own tab is open
        and scores 0.54 there (Maple2 2026-12-19), so that tab is known by
        its CASH STORAGE header. The button comes first: every other tab
        shows it.
        """
        button = self._match(CASH_STORAGE_BUTTON, _TH_TAB)
        if button.found:
            return button
        return self._match(CASH_STORAGE_HEADER, _TH_HEADER)

    def _wait_for_menu_icon(self, timeout: float = 10) -> bool:
        """Wait for the game world menu icon to appear."""
        CursorSafety.move_cursor_safe()

        def check():
            matches = utils.multi_match_scaled(
                config.capture.frame, MENU_ICON, threshold=_TH_ICON
            )
            return bool(matches)

        return wait_with_timeout(check, timeout, timing.get('template_retry_delay'))

    # ------------------------------------------------------------------
    # Internal — Utility Helpers
    # ------------------------------------------------------------------

    def _match(self, template, threshold: float) -> DetectionResult:
        """Match a template in the current frame (utility wrapper).

        Parks the cursor bottom-left: the default top-left spot sits on the
        v255 CASH STORAGE header and hides it (0.99 -> 0.62).
        """
        CursorSafety.move_cursor_safe(CURSOR_PARK)
        adaptive_sleep(timing.get('frame_stabilize'))
        return self.detect_template(template, threshold=threshold, move_cursor_safe=False)

    def _find_and_click(self, template, threshold: float, label: str = "",
                         retries: int = 3) -> bool:
        """Find a template on screen and click it. Retries on failure."""
        for attempt in range(retries):
            result = self._match(template, threshold)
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

    def _wait_for_storage_button(self, timeout: float) -> bool:
        """Wait for the Cash Storage button, saving a screenshot every UI_WAIT_SHOT_S."""
        deadline = time.time() + timeout
        next_shot = time.time() + UI_WAIT_SHOT_S
        while time.time() < deadline:
            if self._match(CASH_STORAGE_BUTTON, _TH_TAB).found:
                return True
            if time.time() >= next_shot:
                debug_shots.save('cashshop', 'enter_waiting')
                next_shot = time.time() + UI_WAIT_SHOT_S
            time.sleep(_SERVER_DELAY)
        print(f"[{self.name}] Timed out waiting for Cash Shop UI")
        return False

    def _wait_for_element(self, template, threshold: float, timeout: float = 10,
                           label: str = "") -> bool:
        """Wait until a template is visible on screen."""
        def check():
            return self._match(template, threshold).found

        found = wait_with_timeout(check, timeout, _SERVER_DELAY)
        if not found and label:
            print(f"[{self.name}] Timed out waiting for {label}")
        return found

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

    def _log_black_evidence(self, to_black_s: float, in_black_s: float):
        """One line on a loading screen that did not clear: a black game, or a capture that stopped?

        The capture hands out its last image until a new one arrives, so a
        capture that stalled on a black image looks like a black game. The
        age of that image tells them apart.
        """
        # Lazy import to avoid circular dependency (notifier imports cash_shop)
        from src.modules.notifier import DARK_PIXEL_LEVEL

        frame = getattr(config.capture, 'frame', None)
        if frame is None:
            picture = 'no frame'
        else:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            dark = np.count_nonzero(gray < DARK_PIXEL_LEVEL) / gray.size
            picture = f"dark share {dark:.2f}, mean {gray.mean():.1f}, spread {gray.std():.1f}"
        print(f"[{self.name}] Loading screen evidence: black {to_black_s:.1f} s after the wait began, "
              f"black for {in_black_s:.1f} s, latest image {_image_age()}, {picture}")

    def _abort(self, reason: str):
        """Clean up after a failed operation: look at the screen, then leave the shop if we may be in it."""
        print(f"[{self.name}] Aborting: {reason}")
        debug_shots.save('cashshop', f'abort_{reason}')
        release_all_keys()

        where = self._where_after_failure()
        if where == STILL_BLACK:
            print(f"[{self.name}] Screen still black {ABORT_BLACK_WAIT_S:.0f} s later, no keys sent")
        elif where == GAME_WORLD:
            print(f"[{self.name}] Back in the game world, no keys sent")
        else:
            self._leave_with_keys()

        debug_shots.save('cashshop', 'abort_after')
        self._restore_state()

    def _where_after_failure(self) -> str:
        """What the screen shows after a failure: STILL_BLACK, GAME_WORLD, IN_SHOP or UNKNOWN.

        Esc and Enter leave the shop, but pressed into a loading screen they
        act on whatever loads next (Maple2 2026-12-12). So a loading screen
        is waited out first, and the keys are only for a shop that is there
        or a screen that is neither shop nor game world.
        """
        was_loading = self._on_loading_screen()
        if was_loading and not self._loading_screen_ends():
            return STILL_BLACK
        if self._in_shop().found:
            return IN_SHOP
        if self._wait_for_menu_icon(timeout=ABORT_MENU_LOOK_S):
            return GAME_WORLD
        # A shop that finished loading late shows its UI some seconds after
        # the loading screen. Without one there is nothing to wait for: a
        # dialog over the shop is answered by the keys right away.
        if was_loading and self._wait_for_storage_button(UI_APPEAR_MIN_S):
            return IN_SHOP
        return UNKNOWN

    def _on_loading_screen(self) -> bool:
        """True while the screen is the flat black of a loading screen."""
        # Lazy import to avoid circular dependency (notifier imports cash_shop)
        from src.modules.notifier import is_black_screen

        return is_black_screen(threshold=0.5, require_flat=True)

    def _loading_screen_ends(self) -> bool:
        """Wait up to ABORT_BLACK_WAIT_S for the loading screen to clear, by the rule the entry uses."""
        return self._wait_loading_screen_over(ABORT_BLACK_WAIT_S)

    def _wait_loading_screen_over(self, timeout: float) -> bool:
        """Wait until the flat black of a loading screen has gone, on LOADING_OVER_LOOKS looks in a row.

        Not notifier.wait_black_screen: that calls a screen clear only when
        hardly a pixel of it is dark (under 5%), and the shop's own front page
        can be dark. On 2026-12-27 its banner was black, 36% of the screen, and
        Maple and Maple2 gave up after 60 s on a shop that had loaded. A
        loading screen is dark and flat; the shop is never flat.
        """
        print(f"[{self.name}] Waiting for the loading screen to end (timeout={timeout}s)")
        start = time.time()
        poll_interval = timing.get('frame_stabilize')
        clear_looks = 0
        while time.time() - start < timeout:
            if config.capture.frame is None or self._on_loading_screen():
                clear_looks = 0      # no image is no proof that the loading screen has gone
            else:
                clear_looks += 1
            if clear_looks >= LOADING_OVER_LOOKS:
                print(f"[{self.name}] Loading screen ended after {time.time() - start:.2f}s")
                return True
            time.sleep(poll_interval)
        return False

    def _leave_with_keys(self):
        """Esc and Enter, up to 3 times, until the cash shop is no longer on screen."""
        for attempt in range(3):
            try:
                operational_press('esc', 1, down_time=0.5)
                time.sleep(_SERVER_DELAY)
                operational_press('enter', 1, down_time=0.5)
                time.sleep(_TRANSITION_DELAY)
            except Exception:
                pass

            # The way out has a loading screen of its own: the shop is not
            # on it, but it is not yet the game world either
            if self._on_loading_screen() and not self._loading_screen_ends():
                print(f"[{self.name}] Loading screen after abort attempt {attempt + 1}/3 did not clear")
                break
            # Not is_active(): its top-left cursor park can hide the storage tab's header
            if not self._in_shop().found:
                break
            print(f"[{self.name}] Still in cash shop after abort attempt {attempt + 1}/3")

    def _restore_state(self):
        """Restore bot state to IDLE after leaving the cash shop."""
        if config.state_manager.state == BotState.IN_CASH_SHOP:
            config.state_manager.set_state(BotState.IDLE)


# Singleton instance
cash_shop = CashShop()
