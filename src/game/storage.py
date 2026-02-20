"""
Storage Controller
===================

Controller for the in-game meso storage interaction.
Opens the town sidebar → Storage panel, enters the PIN,
then stores mesos.
"""

import time

from src.common import config, utils
from src.common.templates import load_template
from src.common.vkeys import operational_click, operational_press
from src.common.bot_state import BotState
from src.common.ui_interfaces import WindowInterface, DetectionResult


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
STORE_MESO = load_template('ui/storage/store_meso.png')


class Storage(WindowInterface):
    """
    Controller for the meso storage interaction.

    Opens the Storage window via the town sidebar, enters the PIN,
    and clicks the store-meso button.

    Usage:
        from src.game import storage

        storage.store_meso()
    """

    VALID_STATES = frozenset({BotState.IDLE})

    def __init__(self):
        super().__init__(name="Storage")

    # ------------------------------------------------------------------
    # WindowInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """Detect if the storage UI is open (store meso button visible)."""
        if STORE_MESO is None:
            return DetectionResult(found=False)
        return self.detect_template(STORE_MESO, threshold=0.8)

    def _do_open(self) -> bool:
        """Open storage via town menu sidebar + PIN entry."""
        from src.game.town_menu import town_menu
        from src.game.game_pin import game_pin

        if not town_menu.click_storage():
            print(f"[{self.name}] Could not open Storage via town menu.")
            return False

        time.sleep(1)
        game_pin.enter_pin()
        return True

    def _do_close(self) -> bool:
        """Close the storage UI."""
        operational_press('esc', 1, down_time=0.5)
        return True

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def store_meso(self):
        """Open storage and click the store-meso button."""
        print("\n[~] Storing mesos...")

        if not self.open(timeout=10.0, max_attempts=2):
            print(f"[{self.name}] Could not open storage. Aborting meso storage.")
            return

        # Find and click the store meso button
        result = self._detect()
        if not result.found or result.position is None:
            print(f"[{self.name}] Could not find store meso button. Aborting.")
            return

        window = config.capture.window
        target = (
            round(result.position[0] + window['left']),
            round(result.position[1] + window['top'])
        )
        operational_click(target, button='left')
        time.sleep(1)

        operational_press('enter', 1, down_time=0.5)
        time.sleep(1)

        operational_press('esc', 1, down_time=0.5)

        print("\n[~] Mesos stored.")
        time.sleep(1)


# Singleton instance
storage = Storage()
