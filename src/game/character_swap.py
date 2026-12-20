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
# The new character loads in 8-17 s as a rule (13 swaps on both VMs, 2026-12-17 to 2026-12-20);
# on Maple2 on 2026-12-20 it took over 46 s. The wait then ended at 30 s, the swap was reported
# complete under the loading screen, and the pet retrieval could not see the Cash Shop button.
_LOADING_TIMEOUT = 120.0   # seconds the loading screen may stay before the swap counts as failed
_LOADING_POLL_S = 0.5
_LOADED_CHECKS = 3         # checks in a row without the loading screen: it fades out, it does not vanish


class SwapError(Exception):
    """Raised when a character swap cannot complete."""


def wait_until_loaded(showing, timeout=_LOADING_TIMEOUT, clock=time.perf_counter, sleep=time.sleep):
    """True once the loading screen has been gone for _LOADED_CHECKS checks in a row; False after TIMEOUT.

    SHOWING() says whether the loading screen is on the current frame.
    """
    deadline = clock() + timeout
    clear = 0
    while clock() < deadline:
        if showing():
            clear = 0
        else:
            clear += 1
        if clear >= _LOADED_CHECKS:
            return True
        sleep(_LOADING_POLL_S)
    return False


def _loading_screen_showing():
    return bool(utils.multi_match_scaled(config.capture.frame, NOW_LOADING, threshold=0.8))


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
            raise SwapError("No preset selected. Cannot swap character.")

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
            raise SwapError("No other presets available. Cannot swap character.")

        print(f"[~] Swapping to preset {next_preset}")
        self._perform_swap(next_preset)

    def swap_to(self, preset: int):
        """Swap to a specific preset (1-4)."""
        if preset < 1 or preset > _MAX_PRESETS:
            raise SwapError(f"Invalid preset {preset}. Must be 1-{_MAX_PRESETS}.")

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
            raise SwapError("Could not open character switch dialog. Aborting swap.")

        # Find header position to anchor preset slot clicks
        result = self._detect()
        if not result.found or result.position is None:
            raise SwapError("Lost character switch header. Aborting swap.")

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
            raise SwapError("Preset slot click failed. Aborting swap.")

        # Wait for and confirm the "Yes" dialog
        yes_found = False
        for _ in range(10):
            if utils.multi_match_scaled(config.capture.frame, YES_BUTTON, threshold=0.9):
                yes_found = True
                break
            time.sleep(0.5)

        if not yes_found:
            raise SwapError("Yes dialog not found. Aborting swap.")

        operational_press('enter', 1, down_time=0.5)

        # Enter PIN
        from src.game.game_pin import game_pin
        if not game_pin.enter_pin():
            raise SwapError("PIN entry failed. Aborting swap.")

        time.sleep(1)
        self._finish_swap(next_preset)

    def _finish_swap(self, next_preset: int):
        """Wait for the new character to load, then record the preset; SwapError if it never loads.

        The preset is recorded either way: the PIN was taken, so the game is
        on the new character whether or not its loading screen ever clears.
        """
        loaded = wait_until_loaded(_loading_screen_showing)
        config.save_preset(next_preset)
        if not loaded:
            raise SwapError(f"Preset {next_preset} was still loading after {_LOADING_TIMEOUT:.0f} s. "
                            "Nothing more was done.")
        print(f"[~] Character swap complete. Now on preset {next_preset}.")
        time.sleep(1)


# Singleton instance
character_swap = CharacterSwap()
