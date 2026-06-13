"""
Notifier Module
================

Monitors the game for dangerous events and takes corrective action:
  - Death detection & revival
  - Black screen recovery (room change, disconnect, server kick)
  - Login screen detection after disconnect
  - Other player detection & auto channel change
  - Rune detection & alerting
  - Max meso handling & character swap scheduling
  - UI cleanup (end chat, unable CC dialogs)
"""

from src.game.storage import storage
from src.game.scheduler import dailies
from src.game.character_swap import character_swap
from src.modules.twilio import notify_number
from src.modules.listener import Listener
from src.game.world_map import world_map
from src.game.game_guide import game_guide
from src.common import config, utils
from src.common.bot_state import BotState
from src.common.timing import timing
import time
import os
import array
import cv2
from src.common.templates import (
    REVIVE_TEMPLATE, ARDENT_TEMPLATE, EXPOSED_TEMPLATE,
    WORLD_MAP_ICON, MAX_MESO, END_CHAT_TEMPLATE, UNABLE_CC_TEMPLATE,
    MENU_ICON,
    thresholds,
    END_CHAT_HASH, UNABLE_CC_HASH
)
import miniaudio
import threading
import numpy as np
from src.common import key_state
from src.routine.components import Point
from src.common.vkeys import key_down, key_up, operational_press, press, click, release_all_keys
from src.game import ardent as ardent_win
from src.game import cash_shop as cash_shop_win
from src.common.interfaces import Configurable
from src.common.events import event_bus

# A rune's symbol on the minimap
RUNE_RANGES = (
    ((141, 148, 245), (146, 158, 255)),
)
rune_filtered = utils.filter_color(cv2.imread('assets/detection/minimap/rune.png'), RUNE_RANGES)
RUNE_TEMPLATE = cv2.cvtColor(rune_filtered, cv2.COLOR_BGR2GRAY)

# Other players' symbols on the minimap
OTHER_RANGES = (
    ((0, 245, 215), (10, 255, 255)),
)
other_filtered = utils.filter_color(cv2.imread('assets/detection/minimap/other_player.png'), OTHER_RANGES)
OTHER_TEMPLATE = cv2.cvtColor(other_filtered, cv2.COLOR_BGR2GRAY)



def get_alert_path(name):
    return os.path.join(Notifier.ALERTS_DIR, f'{name}.mp3')


class _AudioPlayer:
    """Lightweight audio player using miniaudio (replaces pygame.mixer).
    
    Supports load/play/stop/volume for MP3/WAV/OGG alert sounds.
    Uses miniaudio's background playback thread — no SDL dependency.
    """

    def __init__(self):
        self._device = None
        self._volume = 0.5
        self._current_file = None
        self._lock = threading.Lock()

    def load(self, path):
        """Load an audio file for playback."""
        self.stop()
        self._current_file = path

    def set_volume(self, volume):
        """Set playback volume (0.0 to 1.0)."""
        self._volume = max(0.0, min(1.0, volume))

    def play(self, loops=0):
        """Play the loaded audio file.
        
        Args:
            loops: -1 for infinite loop, 0 for single play.
        """
        if not self._current_file:
            return
        self.stop()

        path = self._current_file
        volume = self._volume
        loop = loops == -1

        def _playback():
            with self._lock:
                try:
                    decoded = miniaudio.decode_file(path)
                    samples = decoded.samples
                    # Apply volume scaling
                    if volume < 1.0:
                        samples = array.array(samples.typecode,
                                              (int(s * volume) for s in samples))

                    while True:
                        stream = miniaudio.stream_raw_pcm_memory(
                            samples, decoded.nchannels,
                            miniaudio.width_from_format(decoded.sample_format)
                        )
                        device = miniaudio.PlaybackDevice(
                            output_format=decoded.sample_format,
                            nchannels=decoded.nchannels,
                            sample_rate=decoded.sample_rate
                        )
                        self._device = device
                        device.start(stream)

                        # Wait for playback to finish or stop() to be called
                        while device.running:
                            time.sleep(0.05)

                        device.close()
                        self._device = None

                        if not loop:
                            break
                except Exception:
                    pass

        thread = threading.Thread(target=_playback, daemon=True)
        thread.start()

    def stop(self):
        """Stop current playback."""
        device = self._device
        if device is not None:
            try:
                device.stop()
                device.close()
            except Exception:
                pass
            self._device = None


class Notifier(Configurable):
    DEFAULT_CONFIG = {
        'test': ''
    }
    ALERTS_DIR = os.path.join('assets', 'alerts')

    def __init__(self):
        """Initializes this Notifier object's main thread."""
        super().__init__('notifier')
        config.notifier = self
        self.mixer = _AudioPlayer()

        self.ready = False
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

        self.room_change_threshold = 0.9
        self.rune_alert_delay = 360         # 4.5 minutes

        # Per-iteration state (persists across loop iterations)
        self._prev_others = 0
        self._others = 0
        self._rune_start_time = 0
        self._frame_counter = 0
        self._stray_window_misses = 0
        self._meso_cap_start_preset = None  # Tracks which preset started max-meso rotation

    def start(self):
        """Starts this Notifier's thread."""
        print('\n[~] Started notifier')
        self.thread.start()

    # ==================================================================
    #  Main loop
    # ==================================================================

    def _main(self):
        self.ready = True
        self._rune_start_time = time.time()

        while True:
            if config.state_manager.is_active():
                frame = config.capture.frame
                if frame is None:
                    time.sleep(0.05)
                    continue

                # Copy frame to avoid race with capture thread
                try:
                    frame = frame.copy()
                    height, width = frame.shape[:2]
                except Exception:
                    time.sleep(0.05)
                    continue

                minimap = config.capture.minimap.get('minimap')
                if minimap is None:
                    time.sleep(0.05)
                    continue

                auto_settings = config.gui.settings.auto

                try:
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                except cv2.error:
                    time.sleep(0.05)
                    continue

                self._frame_counter += 1
                minimap_changed = utils.minimap_changed(minimap)

                # --- Priority checks (every frame) ---
                if self._handle_revive(frame, gray, height, width):
                    continue
                if self._handle_black_screen(frame):
                    continue

                try:
                    # --- Scheduled tasks ---
                    self._handle_midnight_swap(auto_settings)
                    self._handle_max_meso(frame, gray, height, width, auto_settings)

                    # --- UI cleanup (periodic) ---
                    self._handle_unable_cc(frame, gray, height)
                    self._handle_end_chat(frame, gray, height)
                    self._handle_stray_windows(frame)

                    # --- Player detection & auto CC ---
                    self._handle_other_players(minimap, minimap_changed, auto_settings)

                    # --- Rune detection ---
                    self._handle_rune(minimap, minimap_changed)
                except Exception as e:
                    print(f'[Notifier] Error in handler: {e}')

            time.sleep(0.05)

    # ==================================================================
    #  Death & revival
    # ==================================================================

    def _handle_revive(self, frame, gray, height, width):
        """Detect death and perform revival sequence. Returns True to skip remaining checks."""
        center_region = (height // 4, 3 * height // 4, width // 4, 3 * width // 4)

        # Template match directly on center ROI (~0.3-0.5ms).
        # No hash pre-screen — death detection is safety-critical and must not
        # produce false negatives due to background-dependent dHash variance
        # (e.g. Ardentmill vs normal map backgrounds).
        revive = utils.multi_match_roi(frame, REVIVE_TEMPLATE, center_region,
                                       threshold=thresholds.REVIVE, gray=gray)
        if len(revive) == 0:
            return False

        print("[Revive] Death detected. Attempting to revive.")
        event_bus.emit('death', severity='warning')
        config.state_manager.set_state(BotState.REVIVING)
        release_all_keys()
        ardent_win.ensure_closed()

        # Press interact until revive template disappears
        while len(revive) > 0:
            release_all_keys()
            time.sleep(0.1)
            key_down(config.bot.config['Interact'])
            time.sleep(1.3)
            key_up(config.bot.config['Interact'])
            time.sleep(0.2)
            revive = utils.multi_match(config.capture.frame, REVIVE_TEMPLATE,
                                       threshold=thresholds.REVIVE)

        print("[Revive] Revive template cleared. Waiting for map to load...")
        if not wait_black_screen(timeout=5):
            print("[Revive] Black screen wait timed out")

        print("[Revive] Map loaded. Resuming bot.")
        self._dismiss_stray_after_revive()
        time.sleep(1)
        config.bot.rune_active = False

        # Reset ardent timer so it doesn't immediately trigger after revival
        if config.ardent:
            config.ardent.reset_timer()

        config.state_manager.set_state(BotState.ENABLED)
        return True

    # ==================================================================
    #  Black screen recovery
    # ==================================================================

    def _handle_black_screen(self, frame):
        """Handle unexpected black screens (room change, disconnect, etc). Returns True to skip remaining checks."""
        if not config.state_manager.should_check_black_screen():
            return False
        if not is_black_screen(frame, threshold=self.room_change_threshold):
            return False

        print("[BlackScreen] Detected.")
        event_bus.emit('black_screen', severity='warning')
        if not wait_black_screen(timeout=30):
            print("[BlackScreen] Wait timed out, resuming anyway")
            return True
        print("[BlackScreen] Ended.")

        # Check if still in game (world map icon = in-game UI present)
        time.sleep(0.5)
        in_game = self._check_in_game()

        if in_game:
            self._handle_in_game_recovery()
        else:
            # Not in game — check for server disconnect / login screen
            self._handle_possible_disconnect()

        return True

    def _check_in_game(self):
        """Check if we're still in the game (world map icon visible)."""
        world_map_icon = utils.multi_match(config.capture.frame, WORLD_MAP_ICON, threshold=0.8)
        return len(world_map_icon) > 0

    def _handle_in_game_recovery(self):
        """Handle recovery when still in-game after black screen (town warp, room change)."""
        from src.game.town_menu import town_menu

        # Check if sent back to town
        in_town = False
        for _ in range(3):
            time.sleep(0.6)
            in_town = town_menu.is_in_town()
            if in_town:
                break
            time.sleep(0.6)

        if in_town:
            print("[BlackScreen] Sent back to town! Checking for exposed message")
            time.sleep(10)
            MAX_EXPOSED_RETRIES = 5
            EXPOSED_CHECK_INTERVAL = 3
            for attempt in range(1, MAX_EXPOSED_RETRIES + 1):
                exposed = utils.multi_match(config.capture.frame, EXPOSED_TEMPLATE, threshold=0.8)
                if len(exposed) > 0:
                    print(f"[BlackScreen] Exposed dialog detected on attempt {attempt}, dismissing")
                    operational_press('enter', 1, down_time=0.5)
                    time.sleep(2)
                    break
                print(f"[BlackScreen] Exposed check attempt {attempt}/{MAX_EXPOSED_RETRIES} — not found")
                time.sleep(EXPOSED_CHECK_INTERVAL)

        # Try to travel back via world map
        print("[BlackScreen] World map detected, attempting to travel back to bookmark...")
        self.mixer.stop()
        config.state_manager.set_state(BotState.IDLE)
        time.sleep(2)
        config.listener.enabled = True
        world_map.travel_to_bookmark()
        time.sleep(1.5)
        config.state_manager.set_state(BotState.ENABLED)

    def _handle_possible_disconnect(self):
        """
        Handle case where we're NOT in game after black screen.

        Checks for disconnected dialog first (dismiss with ESC), then
        checks for the login screen. Both detect_disconnected_dialog()
        and is_active() move the cursor to a safe position internally
        before template detection.
        """
        from src.login.login_screen import login_screen

        print("[BlackScreen] Not in game — checking for server disconnect...")
        time.sleep(1)

        for attempt in range(2):
            if attempt > 0:
                time.sleep(2)

            # Dismiss disconnected dialog first (must clear before login screen is usable)
            if login_screen.detect_disconnected_dialog():
                login_screen.dismiss_disconnected_dialog()

            # Check for login screen (indicates server kicked us out)
            if login_screen.is_active(use_cache=False):
                suffix = " on retry" if attempt > 0 else ""
                print(f"[BlackScreen] Login screen detected{suffix} — server disconnected!")
                event_bus.emit('disconnect', severity='error')
                config.state_manager.set_state(BotState.LOGIN)
                
                # Trigger automatic unattended relogin & resume
                print("[Notifier] Server disconnected. Launching auto-relogin and farming resume...")
                from src.modules.listener import Listener
                threading.Thread(target=Listener.start_login, daemon=True).start()
                return

        # Neither in-game nor at login — unknown state
        print("[BlackScreen] Unknown state after black screen — alerting")
        self._alert('siren')

    # ==================================================================
    #  Scheduled tasks
    # ==================================================================

    def _handle_midnight_swap(self, auto_settings):
        """Check if midnight character swap is needed."""
        if not auto_settings.check_swap_to_first():
            return

        event_bus.emit('midnight_swap_start', severity='info')
        config.state_manager.set_state(BotState.IDLE)
        print("[MidnightSwap] Swapping to first character at midnight")
        time.sleep(0.3)
        release_all_keys()

        if not self._travel_to_town('MidnightSwap'):
            return

        steps = [
            (storage.store_meso, 'Store meso'),
            (cash_shop_win.store_pets, 'Store pets'),
            (character_swap.swap_to_first, 'Swap to preset 1'),
            (cash_shop_win.retrieve_pets, 'Retrieve pets'),
            (dailies.start_dailies, 'Start dailies'),
        ]

        for fn, desc in steps:
            if not self._safe_step(fn, desc, 'MidnightSwap'):
                return

        self._resume_farming('MidnightSwap')

        # New day — clear meso cap and rotation tracking so potions resume
        if hasattr(config, 'consumables'):
            config.consumables.reset_cap()
        self._meso_cap_start_preset = None

        event_bus.emit('midnight_swap_end', severity='info')

    def _handle_max_meso(self, frame, gray, height, width, auto_settings):
        """Check for max meso and handle character swap if configured.

        Rotation tracking: records which preset first hit the cap. After each
        swap, checks if we've looped back to the starting preset — if so, all
        presets are capped. Swaps back to preset 1 and sets meso_capped so
        ConsumableManager stops pressing wealth/union potions.
        """
        stop_on_max = auto_settings.stop_on_max.get()
        if not stop_on_max or auto_settings.check_ignore_automation():
            return

        # All presets already capped this cycle — don't re-trigger swap
        if hasattr(config, 'consumables') and config.consumables.meso_capped:
            return

        bottom_right = frame[height // 2:, width // 2:]
        bottom_right_gray = gray[height // 2:, width // 2:]
        max_meso = utils.multi_match(bottom_right, MAX_MESO, threshold=0.7,
                                     gray=bottom_right_gray)
        if len(max_meso) == 0:
            return

        event_bus.emit('max_meso', severity='info')
        config.state_manager.set_state(BotState.IDLE)
        print("[MaxMeso] Max meso reached")
        time.sleep(0.3)
        release_all_keys()

        # Record which preset started the rotation (first cap detection)
        if self._meso_cap_start_preset is None:
            self._meso_cap_start_preset = config.current_preset
            print(f"[MaxMeso] Rotation started at preset {self._meso_cap_start_preset}")

        if not self._travel_to_town('MaxMeso'):
            return

        swap_char = auto_settings.swap_char.get()
        if not swap_char:
            # No swap configured — store meso and suppress potions
            self._safe_step(storage.store_meso, 'Store meso', 'MaxMeso')
            if hasattr(config, 'consumables'):
                config.consumables.meso_capped = True
                print("[MaxMeso] Single preset capped — suppressing wealth/union potions")
            self._meso_cap_start_preset = None
            self._alert('siren', message='Max meso reached — no swap configured')
            return

        # Store meso FIRST to protect gains before risky swap operations
        pre_swap_steps = [
            (storage.store_meso, 'Store meso'),
            (dailies.complete_dailies, 'Complete dailies'),
            (dailies.collect_union_coins, 'Collect union coins'),
            (cash_shop_win.store_pets, 'Store pets'),
            (character_swap.swap_character, 'Swap character'),
        ]

        for fn, desc in pre_swap_steps:
            if not self._safe_step(fn, desc, 'MaxMeso'):
                return

        # After swap: check if we've looped back to the starting preset
        if config.current_preset == self._meso_cap_start_preset:
            print(f"[MaxMeso] Full rotation complete — all presets capped")
            # Return to main character (preset 1) if not already there
            if config.current_preset != 1:
                if not self._safe_step(cash_shop_win.store_pets, 'Store pets', 'MaxMeso'):
                    return
                if not self._safe_step(character_swap.swap_to_first, 'Swap to first', 'MaxMeso'):
                    return
            if hasattr(config, 'consumables'):
                config.consumables.meso_capped = True
                print("[MaxMeso] Suppressing wealth/union potions until midnight")
            self._meso_cap_start_preset = None
            event_bus.emit('max_meso_all_capped', severity='warning',
                           message='All presets reached daily meso cap')

        # Retrieve pets and start dailies on the new (or final) character
        post_swap_steps = [
            (cash_shop_win.retrieve_pets, 'Retrieve pets'),
            (dailies.start_dailies, 'Start dailies'),
        ]

        for fn, desc in post_swap_steps:
            if not self._safe_step(fn, desc, 'MaxMeso'):
                return

        self._resume_farming('MaxMeso')
        event_bus.emit('max_meso_swap_end', severity='info')

    # ==================================================================
    #  Swap helpers (shared by midnight + max meso flows)
    # ==================================================================

    def _travel_to_town(self, label: str) -> bool:
        """Travel to Henesys and wait for the map to load.

        Returns True if successfully in town, False on failure (alerts user).
        """
        if not game_guide.travel_henesys():
            print(f"[{label}] Failed to initiate travel to Henesys")
            self._alert('siren', message=f'{label} failed — could not travel to town')
            return False

        if not wait_black_screen(timeout=15):
            print(f"[{label}] Black screen timeout after travel")

        # Verify we're in town (brief settle then check)
        time.sleep(1)
        from src.game.town_menu import town_menu
        for _ in range(3):
            if town_menu.is_in_town():
                print(f"[{label}] Arrived in town")
                return True
            time.sleep(1)

        # Couldn't confirm town but may still be in-game — proceed cautiously
        if self._check_in_game():
            print(f"[{label}] In game but couldn't confirm town — proceeding")
            return True

        self._alert('siren', message=f'{label} failed — not in game after travel')
        return False

    def _safe_step(self, fn, desc: str, label: str) -> bool:
        """Execute a single swap step with error handling.

        Returns True on success, False on failure (attempts recovery + alert).
        """
        try:
            print(f"[{label}] {desc}...")
            fn()
            return True
        except Exception as e:
            print(f"[{label}] FAILED at '{desc}': {e}")
            event_bus.emit('swap_error', {
                'label': label, 'step': desc, 'error': str(e),
            }, severity='error')
            self._recover_to_game(label)
            return False

    def _resume_farming(self, label: str):
        """Travel back to farming map, reset timers, and enable bot."""
        try:
            world_map.travel_to_bookmark()
            time.sleep(1.5)
        except Exception as e:
            print(f"[{label}] Failed to travel to bookmark: {e}")
            self._alert('siren', message=f'{label} — could not return to map')
            return

        if config.ardent:
            config.ardent.reset_timer()
        Listener.toggle_enabled()
        print(f"[{label}] Resumed farming")

    def _recover_to_game(self, label: str):
        """Attempt to close all dialogs and get back to a safe game state."""
        print(f"[{label}] Attempting recovery...")
        release_all_keys()
        MAX_ESC_PRESSES = 8
        for i in range(MAX_ESC_PRESSES):
            operational_press('esc', 1, down_time=0.3)
            time.sleep(0.5)
            if self._check_in_game():
                print(f"[{label}] Recovered after {i + 1} ESC presses")
                break

        if self._check_in_game():
            # Try to get back to farming
            self._resume_farming(label)
        else:
            self._alert('siren', message=f'{label} failed — manual intervention needed')

    # ==================================================================
    #  UI cleanup (periodic)
    # ==================================================================

    def _handle_unable_cc(self, frame, gray, height):
        """Dismiss 'unable to change channel' dialog (every 3rd frame)."""
        if self._frame_counter % 3 != 0:
            return
        bottom_half_gray = gray[height // 2:, :]
        if UNABLE_CC_HASH is not None and utils.hash_match(bottom_half_gray, UNABLE_CC_HASH, max_distance=12):
            unable_cc = utils.multi_match_roi(frame, UNABLE_CC_TEMPLATE, 'bottom_half',
                                              threshold=thresholds.UNABLE_CC, gray=gray)
            if len(unable_cc) > 0:
                press('esc', 1, down_time=0.4)

    def _handle_end_chat(self, frame, gray, height):
        """Dismiss end-chat dialog (every 5th frame)."""
        if self._frame_counter % 5 != 0:
            return
        bottom_half_gray = gray[height // 2:, :]
        if END_CHAT_HASH is not None and utils.hash_match(bottom_half_gray, END_CHAT_HASH, max_distance=12):
            end_chat = utils.multi_match_roi(frame, END_CHAT_TEMPLATE, 'bottom_half',
                                             threshold=thresholds.END_CHAT, gray=gray)
            if len(end_chat) > 0 and config.capture.window is not None:
                end_chat_pos = min(end_chat, key=lambda p: p[0])
                target = (
                    round(end_chat_pos[0] + config.capture.window['left']),
                    round(end_chat_pos[1] + config.capture.window['top'])
                )
                click(target, button='left')
                time.sleep(0.2)
                click(target, button='left')
                time.sleep(0.2)
                click((target[0] + 350, target[1]), button='left')
                time.sleep(5)

    def _handle_stray_windows(self, frame):
        """Dismiss stray popup windows blocking the game UI.

        Runs every 30th frame (~1.5s). Only active in ENABLED state.
        Uses menu icon absence as signal that a window is covering the UI.
        Requires 3 consecutive misses (~4.5s) to avoid false positives
        from skill effects or brief visual transitions.
        """
        if self._frame_counter % 30 != 0:
            return
        if config.state_manager.state != BotState.ENABLED:
            self._stray_window_misses = 0
            return
        if MENU_ICON is None:
            return
        if is_black_screen(frame, threshold=0.5):
            self._stray_window_misses = 0
            return

        menu_matches = utils.multi_match(frame, MENU_ICON, threshold=thresholds.MENU_ICON)
        if menu_matches:
            self._stray_window_misses = 0
            return

        self._stray_window_misses += 1
        if self._stray_window_misses < 3:
            return

        print("[Notifier] Stray window detected — dismissing with ESC")
        event_bus.emit('stray_window', severity='warning')
        operational_press('esc', 1, down_time=0.3)
        time.sleep(0.5)
        self._stray_window_misses = 0

    def _dismiss_stray_after_revive(self):
        """Press ESC to dismiss stray windows after revival.

        Stops when the menu icon becomes visible (game UI is clear)
        or after max attempts.
        """
        if MENU_ICON is None:
            return
        for i in range(5):
            time.sleep(0.3)
            frame = config.capture.frame
            if frame is None:
                continue
            menu_matches = utils.multi_match(frame, MENU_ICON, threshold=thresholds.MENU_ICON)
            if menu_matches:
                if i > 0:
                    print(f"[Revive] Cleared stray windows after {i} ESC press(es)")
                return
            operational_press('esc', 1, down_time=0.3)
        print("[Revive] Warning: could not confirm clear UI after 5 ESC presses")

    # ==================================================================
    #  Player detection & auto CC
    # ==================================================================

    def _handle_other_players(self, minimap, minimap_changed, auto_settings):
        """Detect other players and handle auto channel change."""
        if minimap_changed:
            if minimap.size == 0 or len(minimap.shape) < 3:
                return
            filtered = utils.filter_color(minimap, OTHER_RANGES)
            self._others = len(utils.multi_match(filtered, OTHER_TEMPLATE,
                                                 threshold=thresholds.OTHER_PLAYER))
        if self._others != self._prev_others:
            event_bus.emit('player_count', {'count': self._others})

        auto_cc = auto_settings.auto_cc.get()
        if auto_cc:
            if self._others:
                config.state_manager.set_state(BotState.CHANGING_CHANNELS)
                event_bus.emit('channel_change', {'reason': 'other_player'})
                print("[AutoCC] Attempting channel change")
                release_all_keys()
                time.sleep(1)
                press(config.bot.config["Change Channel"], 1, down_time=0.4)
                press('right', 1, down_time=0.2)
                press('enter', 1, down_time=0.4)
                if not wait_black_screen(timeout=15):
                    print('[AutoCC] Black screen timed out')
                    self._alert('siren', message='Auto CC failed')
                    return
                print('[AutoCC] Complete, resuming bot')
                time.sleep(1)
                config.state_manager.set_state(BotState.ENABLED)
        else:
            if self._others != self._prev_others:
                if self._others > self._prev_others:
                    self._ping('ding')
                self._prev_others = self._others

    # ==================================================================
    #  Rune detection
    # ==================================================================

    def _handle_rune(self, minimap, minimap_changed):
        """Detect runes on minimap and alert if unsolved for too long."""
        now = time.time()
        if not config.bot.rune_active:
            matches = []
            if minimap_changed:
                if minimap.size == 0 or len(minimap.shape) < 3:
                    return
                filtered = utils.filter_color(minimap, RUNE_RANGES)
                matches = utils.multi_match(filtered, RUNE_TEMPLATE, threshold=thresholds.RUNE)
            self._rune_start_time = now
            if matches and config.routine.sequence:
                abs_rune_pos = (matches[0][0], matches[0][1])
                config.bot.rune_pos = utils.convert_to_relative(abs_rune_pos, minimap)
                distances = list(map(distance_to_rune, config.routine.sequence))
                index = np.argmin(distances)
                config.bot.rune_closest_pos = config.routine[index].location
                config.bot.rune_active = True
                event_bus.emit('rune_detected', {
                    'pos': list(config.bot.rune_pos),
                    'closest_point': list(config.bot.rune_closest_pos),
                })
                self._ping('rune_appeared', volume=0.75)
        elif now - self._rune_start_time > self.rune_alert_delay:
            config.bot.rune_active = False
            event_bus.emit('rune_timeout', severity='warning')
            self._alert('siren', message="Couldn't solve a rune")

    # ==================================================================
    #  Alerts & notifications
    # ==================================================================

    def _alert(self, name, volume=0.75, message="I'm stuck"):
        """
        Plays an alert to notify user of a dangerous event. Stops the alert
        once the key bound to 'Start/stop' is pressed.
        """
        # Preserve LOGIN state — don't clobber it with IDLE when alerting
        # after a disconnect detection
        if not config.state_manager.is_in_login_flow():
            config.state_manager.set_state(BotState.IDLE)
        config.listener.enabled = False
        self.mixer.load(get_alert_path(name))
        self.mixer.set_volume(volume)
        self.mixer.play(-1)
        notify_number(message)
        while not key_state.is_pressed(config.listener.config['Start/stop']):
            time.sleep(0.1)
        self.mixer.stop()
        time.sleep(2)
        config.listener.enabled = True

    def _ping(self, name, volume=0.5):
        """A quick notification for non-dangerous events."""
        self.mixer.load(get_alert_path(name))
        self.mixer.set_volume(volume)
        self.mixer.play()


#################################
#       Helper Functions        #
#################################
def distance_to_rune(point):
    """
    Calculates the distance from POINT to the rune.
    :param point:   The position to check.
    :return:        The distance from POINT to the rune, infinity if it is not a Point object.
    """

    if isinstance(point, Point):
        return utils.distance(config.bot.rune_pos, point.location)
    return float('inf')

def is_black_screen(frame=None, threshold=0.9):
    """
    Check if the current frame is a black screen.
    Centralized function for consistent black screen detection across the codebase.
    
    :param frame:       Frame to check. If None, uses current capture frame.
    :param threshold:   Ratio of dark pixels (< 15 brightness) to consider as black screen.
                        Default 0.9 (90% dark pixels). Use lower values for stricter detection.
    :return:            True if black screen detected, False otherwise.
    """
    if frame is None:
        frame = config.capture.frame
    if frame is None:
        return False
    
    height, width = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    dark_ratio = np.count_nonzero(gray < 15) / height / width
    return dark_ratio > threshold


def wait_black_screen(timeout=None, confirm_frames=3):
    """
    Waits for the black screen to clear.
    Uses adaptive timing based on system performance.
    Requires multiple consecutive non-black frames for confirmation to avoid false positives.
    
    :param timeout:         Maximum seconds to wait before giving up. Uses adaptive default if None.
    :param confirm_frames:  Number of consecutive non-black frames required to confirm clear.
    :return:                True if map loaded, False if timed out.
    """
    if timeout is None:
        # Adaptive timeout based on system performance
        timeout = timing.get('teleport_wait') * 4
        timeout = max(15, min(60, timeout))
    
    print(f"Waiting for black screen to clear (timeout={timeout}s, confirm_frames={confirm_frames})")
    start_time = time.time()
    poll_interval = timing.get('frame_stabilize')
    clear_count = 0  # Count consecutive non-black frames
    
    while True:
        # Check for timeout
        if time.time() - start_time > timeout:
            print(f"[!] Black screen timeout after {timeout}s")
            return False
            
        frame = config.capture.frame
        if frame is None:
            time.sleep(poll_interval)
            continue
        
        # Use centralized is_black_screen with stricter threshold for "is clear" check
        if not is_black_screen(frame, threshold=0.05):
            clear_count += 1
            if clear_count >= confirm_frames:
                elapsed = time.time() - start_time
                print(f"Black screen cleared after {elapsed:.2f}s")
                return True
        else:
            clear_count = 0  # Reset if we see a black frame again
        
        time.sleep(poll_interval)  # Adaptive polling