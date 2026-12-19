"""
Scheduler Controller
===================

Controller for in-game daily tasks: scheduler, daily gift, union coins.
Uses the WindowInterface pattern for state validation and template helpers.

The scheduler controller doesn't maintain a persistent window, but wraps
individual daily task flows that each involve opening/closing various
dialogs.
"""

import time

from src.common import config, debug_shots, utils
from src.common.bot_state import BotState
from src.common.templates import load_template, thresholds
from src.common.timing import wait_with_timeout
from src.common.ui_interfaces import CursorSafety, DetectionResult, WindowInterface
from src.common.vkeys import operational_click, operational_press

# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
SCHEDULER_ICON = load_template('ui/daily/scheduler_icon.png')
SCHEDULER_HEADER = load_template('ui/daily/scheduler_header.png')
SCHEDULER_TEXT = load_template('ui/daily/scheduler_text.png')
DAILY_GIFT_CLAIM = load_template('ui/daily/daily_gift_claim.png')
OK_BUTTON = load_template('ui/buttons/ok.png')
UNION_RECEIVE_COINS = load_template('ui/union/receive_coins.png')
MAPLE_ADMIN = load_template('ui/daily/maple_admin.png')
# The Maple Union window's ATTACK UNIT side tab (Maple2 2026-12-19, the window
# left open over the buff bar). 1.0 there, at most 0.67 on 17 other buff bar
# pictures and the game-world fixtures.
UNION_WINDOW_TAB = load_template('ui/union/window_tab.png')
_TH_UNION_WINDOW = thresholds.DEFAULT

# Esc closes the Union window; with no window open it opens the game MENU, so
# Esc is pressed only while the window is seen, at most this many more times.
UNION_CLOSE_PRESSES = 3
UNION_CLOSE_WAIT_S = 2.0   # after an Esc, wait this long for the window to go
UNION_CLOSE_POLL_S = 0.3

# Pixel offsets from scheduler header center for button clicks
_START_BUTTON_OFFSET = (200, 75)
_COMPLETE_BUTTON_OFFSET = (250, 75)
_TEXT_CLICK_OFFSET = (-50, 40)


class Dailies(WindowInterface):
    """
    Controller for daily task automation.

    Wraps scheduler interaction, daily gift claiming, and union coin
    collection into a unified controller.

    Usage:
        from src.game import dailies

        dailies.start_dailies()
        dailies.complete_dailies()
        dailies.collect_union_coins()
    """

    VALID_STATES = frozenset({BotState.IDLE})

    def __init__(self):
        super().__init__(name="Dailies")

    # ------------------------------------------------------------------
    # WindowInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """
        Detect if the scheduler window is open.

        Dailies doesn't have a single persistent UI — this checks
        for the scheduler header as a proxy.
        """
        if SCHEDULER_HEADER is None:
            return DetectionResult(found=False)
        return self.detect_template(SCHEDULER_HEADER, threshold=0.8)

    def _do_open(self) -> bool:
        """Open the scheduler window by clicking its icon."""
        return self._click_scheduler_icon()

    def _do_close(self) -> bool:
        """Close the scheduler window by clicking its icon (toggle)."""
        return self._click_scheduler_icon()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start_dailies(self):
        """Open the scheduler and start daily tasks."""
        print("\n[~] Starting dailies...")

        if not self.open(timeout=10.0, max_attempts=3):
            print("[!] Could not open scheduler. Aborting dailies.")
            return

        # Click the start button (offset from header)
        result = self._detect()
        if result.found and result.position is not None:
            window = config.capture.window
            offset_x, offset_y = utils.scale_offset(*_START_BUTTON_OFFSET)
            target = (
                round(result.position[0] + window['left'] + offset_x),
                round(result.position[1] + window['top'] + offset_y)
            )
            operational_click(target, button='left')
            time.sleep(1)

        # Close scheduler
        print("\n[~] Closing scheduler...")
        self.close(timeout=10.0, max_attempts=5)
        time.sleep(1)
        print("\n[~] Dailies started.")
        time.sleep(1)

    def complete_dailies(self):
        """Complete daily tasks: scheduler completion, daily gift, claims."""
        print("\n[~] Completing dailies...")

        if not self.open(timeout=10.0, max_attempts=3):
            print("[!] Could not open scheduler. Aborting dailies.")
            return

        # Click the complete button (offset from header)
        result = self._detect()
        if result.found and result.position is not None:
            window = config.capture.window
            offset_x, offset_y = utils.scale_offset(*_COMPLETE_BUTTON_OFFSET)
            target = (
                round(result.position[0] + window['left'] + offset_x),
                round(result.position[1] + window['top'] + offset_y)
            )
            operational_click(target, button='left')
            time.sleep(2)

        # Check for scheduler text (completion dialog)
        self._handle_scheduler_text()

        # Close scheduler
        print("\n[~] Closing scheduler...")
        self.close(timeout=10.0, max_attempts=5)
        time.sleep(1)

        # Claim daily gift
        self._claim_daily_gift()

        print("\n[~] Dailies completed.")
        time.sleep(1)

    def collect_union_coins(self):
        """Open Maple Union and collect coins."""
        print("\n[~] Collecting union coins...")

        from src.game.game_menu import game_menu
        if not game_menu.click_maple_union():
            print("\n[!] Could not open Maple Union. Skipping.")
            return
        time.sleep(0.3)

        coins = self._find_with_retries(UNION_RECEIVE_COINS, retries=5)
        if not coins:
            print("\n[!] Could not find union receive coins button. Skipping.")
            time.sleep(1)
            operational_press('esc', 1, down_time=0.5)
            time.sleep(1)
            self._confirm_union_closed()
            return

        window = config.capture.window
        target = (
            round(coins[0] + window['left']),
            round(coins[1] + window['top'])
        )
        operational_click(target, button='left')
        time.sleep(1)

        operational_press('enter', 1, down_time=0.5)
        time.sleep(0.5)
        operational_press('enter', 1, down_time=0.5)
        time.sleep(0.5)
        operational_press('esc', 1, down_time=0.5)

        print("\n[~] Union coins collected.")
        time.sleep(1)
        self._confirm_union_closed()

    def _confirm_union_closed(self) -> bool:
        """Look that the Maple Union window is gone after its Esc; Esc again while it is seen (bounded).

        The Esc was pressed blind, and the window stayed open over the buff
        bar into the pet storage, hiding Dark Sight (Maple2 2026-12-19).
        """
        if UNION_WINDOW_TAB is None:
            print("\n[!] Union window template not loaded, cannot confirm the window closed")
            return False
        CursorSafety.move_cursor_safe()
        for attempt in range(1, UNION_CLOSE_PRESSES + 1):
            if self._union_window_gone():
                return True
            print(f"\n[!] Maple Union window still open, pressing Esc ({attempt}/{UNION_CLOSE_PRESSES})")
            operational_press('esc', 1, down_time=0.5)
        if self._union_window_gone():
            return True
        print(f"\n[!] Maple Union window is still open after {UNION_CLOSE_PRESSES} more Esc presses")
        debug_shots.save('dailies', 'union_window_open')
        return False

    def _union_window_gone(self) -> bool:
        """Wait up to UNION_CLOSE_WAIT_S for the Union window to leave the screen."""
        def gone():
            return not utils.multi_match(config.capture.frame, UNION_WINDOW_TAB,
                                         threshold=_TH_UNION_WINDOW)

        return wait_with_timeout(gone, UNION_CLOSE_WAIT_S, UNION_CLOSE_POLL_S)

    # ------------------------------------------------------------------
    # Internal — Scheduler
    # ------------------------------------------------------------------

    def _click_scheduler_icon(self) -> bool:
        """Find and click the scheduler icon."""
        if SCHEDULER_ICON is None:
            return False

        pos = self._find_with_retries(SCHEDULER_ICON, retries=5, threshold=0.9)
        if pos is None:
            return False

        window = config.capture.window
        target = (
            round(pos[0] + window['left']),
            round(pos[1] + window['top'])
        )
        operational_click(target, button='left')
        time.sleep(0.3)

        # Move cursor away so template matching can retry
        CursorSafety.move_cursor_safe()
        return True

    def _handle_scheduler_text(self):
        """Handle the scheduler completion text dialog if present."""
        text_pos = self._find_with_retries(SCHEDULER_TEXT, retries=3)
        if text_pos is None:
            print("\n[!] Could not find scheduler text. Skipping daily completion.")
            return

        print("\n[!] Found scheduler text. Completing dailies...")
        window = config.capture.window
        offset_x, offset_y = utils.scale_offset(*_TEXT_CLICK_OFFSET)
        target = (
            round(text_pos[0] + window['left'] + offset_x),
            round(text_pos[1] + window['top'] + offset_y)
        )
        operational_click(target, button='left')
        time.sleep(1)

        # Check for maple admin dialog
        admin_pos = self._find_with_retries(MAPLE_ADMIN, retries=5)
        if admin_pos:
            operational_press('enter', 1, down_time=0.5)
            time.sleep(1)

    def _claim_daily_gift(self):
        """Open daily gift and claim it."""
        from src.game.game_menu import game_menu
        if not game_menu.click_daily_gift():
            print("\n[!] Could not open Daily Gift. Skipping.")
            return

        time.sleep(1)

        claim_pos = self._find_with_retries(DAILY_GIFT_CLAIM, retries=3)
        if claim_pos is None:
            print("\n[!] Could not find daily gift claim button. Skipping.")
            time.sleep(1)
            return

        print("\n[!] Found daily gift claim button. Claiming daily gift...")
        window = config.capture.window
        target = (
            round(claim_pos[0] + window['left']),
            round(claim_pos[1] + window['top'])
        )
        operational_click(target, button='left')
        time.sleep(1)

        # Click through OK buttons
        self._click_ok_buttons()

        operational_press('esc', 1, down_time=0.5)
        time.sleep(1)

    def _click_ok_buttons(self):
        """Click OK buttons until they stop appearing."""
        retries = 5
        ok_pos = self._find_with_retries(OK_BUTTON, retries=3)
        while ok_pos and retries > 0:
            window = config.capture.window
            target = (
                round(ok_pos[0] + window['left']),
                round(ok_pos[1] + window['top'])
            )
            operational_click(target, button='left')
            time.sleep(1)

            # Move cursor away so next OK button can be detected
            CursorSafety.move_cursor_safe()
            time.sleep(1)

            ok_pos = self._find_with_retries(OK_BUTTON, retries=1)
            retries -= 1

    # ------------------------------------------------------------------
    # Internal — Helpers
    # ------------------------------------------------------------------

    def _find_with_retries(self, template, retries: int = 3,
                           threshold: float = 0.8):
        """
        Search for a template with retries.

        Args:
            template: Template image to find.
            retries: Number of attempts.
            threshold: Match threshold.

        Returns:
            (x, y) frame coordinates of the leftmost match, or None.
        """
        if template is None:
            return None

        for _ in range(retries):
            matches = utils.multi_match_scaled(config.capture.frame, template,
                                        threshold=threshold)
            if matches:
                return min(matches, key=lambda p: p[0])
            time.sleep(0.6)

        return None


# Singleton instance
dailies = Dailies()
