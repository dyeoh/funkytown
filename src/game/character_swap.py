"""
Character Swap Controller
==========================

Controller for swapping between character presets via the in-game
Change Character dialog.

Uses the GameMenu to open the character switch screen, then clicks
the target preset slot and confirms the swap.
"""

import os
import time

from src.common import config, utils
from src.common.templates import load_template
from src.common.vkeys import operational_click, operational_press
from src.common.bot_state import BotState
from src.common.ui_interfaces import WindowInterface, DetectionResult


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
CHARACTER_SWITCH_HEADER = load_template('character_switch_header.png')
YES_BUTTON = load_template('yes_button.png')
NOW_LOADING = load_template('now_loading.png')

# Character select slot layout offsets (pixels from header center)
_PRESET_SLOT_WIDTH = 115
_PRESET_SLOT_Y_OFFSET = 100
_MAX_PRESETS = 4


class CharacterSwap(WindowInterface):
    """
    Controller for the character swap dialog.

    Opens the Change Character screen from the game menu, clicks the
    target preset slot, confirms the swap, and enters the PIN.

    Usage:
        from src.game import character_swap

        character_swap.swap_character()
        character_swap.swap_to_first()
    """

    VALID_STATES = frozenset({BotState.IDLE})

    def __init__(self):
        super().__init__(name="CharacterSwap")

    # ------------------------------------------------------------------
    # WindowInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """Detect if the character switch dialog is visible."""
        if CHARACTER_SWITCH_HEADER is None:
            return DetectionResult(found=False)
        return self.detect_template(CHARACTER_SWITCH_HEADER, threshold=0.9)

    def _do_open(self) -> bool:
        """Open via Game Menu → Change Character."""
        from src.game.game_menu import game_menu
        return game_menu.click_change_character()

    def _do_close(self) -> bool:
        """Close the character switch dialog."""
        operational_press('escape', 1, down_time=0.1)
        return True

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def swap_character(self):
        """Swap to the next available preset in round-robin order."""
        if config.current_preset is None:
            print("[!] No preset selected. Cannot swap character.")
            return

        current_preset = config.current_preset
        print(f"[~] Swapping from preset {current_preset}")

        next_preset = None
        for offset in range(1, _MAX_PRESETS + 1):
            i = ((current_preset - 1 + offset) % _MAX_PRESETS) + 1
            cmd_book_key = f'CMD_BOOK_{i}'
            routine_key = f'ROUTINE_{i}'
            if os.getenv(cmd_book_key) and os.getenv(routine_key) and i != current_preset:
                next_preset = i
                break

        if next_preset is None:
            print("[!] No other presets available. Cannot swap character.")
            return

        print(f"[~] Swapped to preset {next_preset}")
        self._perform_swap(next_preset)

    def swap_to_first(self):
        """Swap back to preset 1."""
        if config.current_preset is None:
            print("[!] No preset selected. Cannot swap character.")
            return

        if config.current_preset == 1:
            print("[!] Already on preset 1. No swap needed.")
            return

        print(f"[~] Swapping from preset {config.current_preset}")
        print("[~] Swapped to preset 1")
        self._perform_swap(1)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _perform_swap(self, next_preset: int):
        """Execute the UI sequence to swap to the given preset."""
        config.gui.view.status._load_preset(next_preset)
        time.sleep(1)

        # Open character switch dialog
        if not self.open(timeout=10.0, max_attempts=3):
            print("[!] Could not open character switch dialog. Aborting swap.")
            return

        # Find header position to anchor preset slot clicks
        result = self._detect_open()
        if not result.found or result.position is None:
            print("[!] Lost character switch header. Aborting swap.")
            return

        header_pos = result.position
        window = config.capture.window
        target_x = round(header_pos[0] + window['left'])
        target_y = round(header_pos[1] + window['top'])

        # Click the target preset slot
        offset = next_preset - 1
        slot_x = target_x + (_PRESET_SLOT_WIDTH * offset)
        slot_y = target_y + _PRESET_SLOT_Y_OFFSET
        operational_click((slot_x, slot_y), button='left', clicks=2)

        # Wait for and confirm the "Yes" dialog
        yes_found = False
        for _ in range(10):
            if utils.multi_match(config.capture.frame, YES_BUTTON, threshold=0.9):
                yes_found = True
                break
            time.sleep(0.5)

        if yes_found:
            operational_press('enter', 1, down_time=0.5)

        # Enter PIN
        from src.game.game_pin import game_pin
        game_pin.enter_pin()

        # Wait for loading screen to finish
        time.sleep(1)
        loading = utils.multi_match(config.capture.frame, NOW_LOADING, threshold=0.8)
        while loading:
            loading = utils.multi_match(config.capture.frame, NOW_LOADING, threshold=0.8)
            time.sleep(0.5)

        print("[~] Character swap complete.")
        time.sleep(1)


# Singleton instance
character_swap = CharacterSwap()
