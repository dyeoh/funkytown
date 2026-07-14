"""
Character Swap Controller
==========================

Controller for swapping between character presets via the in-game
Change Character dialog.

Uses the GameMenu to open the character switch screen, then clicks
the target preset slot and confirms the swap.
"""

import time

from src.common import config, utils
from src.common.bot_state import BotState
from src.common.click_verify import verified_interception_click
from src.common.local_settings import local_settings
from src.common.templates import load_template
from src.common.ui_interfaces import DetectionResult, WindowInterface
from src.common.vkeys import operational_press

# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
CHARACTER_SWITCH_HEADER = load_template('ui/character/switch_header.png')
YES_BUTTON = load_template('ui/buttons/yes.png')
NOW_LOADING = load_template('ui/character/now_loading.png')

# Character select slot layout offsets (pixels from header center)
_PRESET_SLOT_WIDTH = 115
_PRESET_SLOT_Y_OFFSET = 100
_MAX_PRESETS = 4
_LOADING_TIMEOUT = 30  # Max seconds to wait for loading screen to clear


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
            preset_data = local_settings.get_preset(i)
            if preset_data and i != current_preset:
                next_preset = i
                break

        if next_preset is None:
            print("[!] No other presets available. Cannot swap character.")
            return

        print(f"[~] Swapped to preset {next_preset}")
        self._perform_swap(next_preset)

    def swap_to(self, preset: int):
        """Swap to a specific preset (1-4)."""
        if preset < 1 or preset > _MAX_PRESETS:
            print(f"[!] Invalid preset {preset}. Must be 1-{_MAX_PRESETS}.")
            return

        if config.current_preset == preset:
            print(f"[!] Already on preset {preset}. No swap needed.")
            return

        print(f"[~] Swapping from preset {config.current_preset} to preset {preset}")
        self._perform_swap(preset)

    def swap_to_first(self):
        """Swap back to preset 1."""
        self.swap_to(1)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _perform_swap(self, next_preset: int):
        """Execute the UI sequence to swap to the given preset."""
        # Open character switch dialog
        if not self.open(timeout=10.0, max_attempts=3):
            print("[!] Could not open character switch dialog. Aborting swap.")
            return

        # Find header position to anchor preset slot clicks
        result = self._detect()
        if not result.found or result.position is None:
            print("[!] Lost character switch header. Aborting swap.")
            return

        header_pos = result.position
        window = config.capture.window
        target_x = round(header_pos[0] + window['left'])
        target_y = round(header_pos[1] + window['top'])

        # Click the target preset slot (verified double-click). Slot pitch and
        # drop are in reference pixels — scale them to the client, or the slot
        # clicks drift further off with each preset on a resized/VM client.
        offset = next_preset - 1
        slot_dx, slot_dy = utils.scale_offset(_PRESET_SLOT_WIDTH * offset,
                                              _PRESET_SLOT_Y_OFFSET)
        slot_x = target_x + slot_dx
        slot_y = target_y + slot_dy
        if not verified_interception_click(
            (slot_x, slot_y), clicks=2, max_wait=3.0,
            label=f"Preset slot {next_preset}",
        ):
            print("[!] Preset slot click failed. Aborting swap.")
            return

        # Wait for and confirm the "Yes" dialog
        yes_found = False
        for _ in range(10):
            if utils.multi_match_scaled(config.capture.frame, YES_BUTTON, threshold=0.9):
                yes_found = True
                break
            time.sleep(0.5)

        if not yes_found:
            print("[!] Yes dialog not found. Aborting swap.")
            return

        operational_press('enter', 1, down_time=0.5)

        # Enter PIN
        from src.game.game_pin import game_pin
        if not game_pin.enter_pin():
            print("[!] PIN entry failed. Aborting swap.")
            return

        # Wait for loading screen to finish (with timeout)
        time.sleep(1)
        start = time.time()
        while time.time() - start < _LOADING_TIMEOUT:
            if not utils.multi_match_scaled(config.capture.frame, NOW_LOADING, threshold=0.8):
                break
            time.sleep(0.5)

        # Update preset tracking after successful swap
        config.save_preset(next_preset)
        print(f"[~] Character swap complete. Now on preset {next_preset}.")
        time.sleep(1)


# Singleton instance
character_swap = CharacterSwap()
