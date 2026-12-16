"""A keyboard listener to track user inputs."""

import threading
import time
import winsound
from datetime import datetime

from src.common import config, key_state, utils
from src.common.bot_state import LOGIN_STATES, BotState
from src.common.interfaces import Configurable
from src.common.timing import timing
from src.common.vkeys import operational_press
from src.game import cash_shop
from src.game.character_swap import character_swap
from src.game.scheduler import dailies
from src.game import location
from src.login.login_flow import login_flow
from src.modules.farm_start import farm_start


class Listener(Configurable):
    DEFAULT_CONFIG = {
        'Start/stop': 'f10',
        'Reload routine': 'f6',
        'Record position': 'f7',
        'Store pets': 'f8',
        'Retrieve pets': 'f9',
        'Travel and start': 'f5',
        'Swap next character': 'f4',
        'Login': 'f3'
    }
    BLOCK_DELAY = 1         # Delay after blocking restricted button press

    def __init__(self):
        """Initializes this Listener object's main thread."""

        super().__init__('controls')
        config.listener = self

        self.enabled = False
        self.ready = False
        self.block_time = 0
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

        # Register bot state change listener for auto login
        config.state_manager.add_listener(self._on_bot_state_change)

    def _on_bot_state_change(self, new_state: BotState):
        """State change listener callback to trigger auto login.

        Fires on any LOGIN_STATES member, not just LOGIN — the client can
        land directly on channel or character select (e.g. saved
        credentials skip the login screen), and login_flow's own resumable
        phase detection already knows how to pick up from any of these.
        """
        if new_state in LOGIN_STATES and getattr(config, 'enable_auto_login', False):  # noqa: SIM102
            # Cheap early-exit only — the authoritative duplicate guard is
            # login_flow.start()'s lock, since other triggers (F3, notifier's
            # disconnect handler) can race this one to request a login too.
            if not login_flow.is_running():
                print(f"\n[AutoLogin] Bot state changed to {new_state.value}. "
                      "Automatically starting login flow...")
                # Spawn in a separate thread to prevent blocking the state notifier thread
                threading.Thread(target=Listener.start_login, daemon=True).start()

    def start(self):
        """
        Starts listening to user inputs.
        :return:    None
        """

        print('\n[~] Started keyboard listener')
        self.thread.start()

    def _main(self):
        """
        Constantly listens for user inputs and updates variables in config accordingly.
        Uses adaptive polling for better responsiveness on different systems.
        :return:    None
        """

        self.ready = True
        while True:
            if self.enabled:
                if key_state.is_pressed(self.config['Start/stop']):
                    if not farm_start.cancel():      # during a trip the key stops the trip
                        Listener.toggle_enabled()
                elif farm_start.active:
                    pass                             # the trip has the keyboard and the mouse
                elif key_state.is_pressed(self.config['Reload routine']):
                    Listener.reload_routine()
                elif self.restricted_pressed('Record position'):
                    Listener.record_position()
                elif self.restricted_pressed('Store pets'):
                    Listener.store_pets()
                elif self.restricted_pressed('Retrieve pets'):
                    Listener.retrieve_pets()
                elif self.restricted_pressed('Travel and start'):
                    Listener.travel_and_start()
                elif self.restricted_pressed('Swap next character'):
                    character_swap.swap_character()
                elif self.restricted_pressed('Login'):
                    Listener.start_login()
            # Adaptive polling interval
            time.sleep(timing.get('position_update'))

    def restricted_pressed(self, action):
        """Returns whether the key bound to ACTION is pressed only if the bot is disabled."""

        if key_state.is_pressed(self.config[action]):
            if config.state_manager.state != BotState.ENABLED:
                return True
            now = time.time()
            if now - self.block_time > Listener.BLOCK_DELAY:
                print(f"\n[!] Cannot use '{action}' while Auto Maple is enabled")
                self.block_time = now
        return False

    @staticmethod
    def travel_and_start():
        """Run dailies, travel to the farming bookmark, then start the bot.

        Guards on `config.ensure_current_preset()` first — the max-meso
        rotation relies on `config.current_preset` being set, and this is
        the only start path that never went through the GUI preset button.
        Refuses to start (and does not toggle the bot on) if no preset is
        configured.
        """
        if farm_start.active:
            print('[Start] A trip to the farming map is already under way (the start/stop key ends it)')
            return
        if not config.ensure_current_preset():
            return

        dailies.start_dailies()
        # Not on this thread: it may be the hotkeys' own, and start/stop must end the trip at any moment.
        threading.Thread(target=farm_start.resume_farming, args=('Start',), daemon=True).start()

    @staticmethod
    def toggle_enabled():
        """Resumes or pauses the current routine. Plays a sound to notify the user."""

        config.bot.rune_active = False

        if config.state_manager.state != BotState.ENABLED:
            if location.look(config.capture.frame) is location.Location.TOWN:
                print('[!] Starting in town: the routine is made for the farming map (F5 travels there first)')
            Listener.recalibrate_minimap()      # Recalibrate only when being enabled.
            config.state_manager.set_state(BotState.ENABLED)
        else:
            config.state_manager.set_state(BotState.IDLE)

        utils.print_state()

        if config.state_manager.state == BotState.ENABLED:
            winsound.Beep(784, 333)     # G5
        else:
            winsound.Beep(523, 333)     # C5
        time.sleep(0.267)

    @staticmethod
    def reload_routine():
        # Reload is consumed by the bot thread at its loop boundary, so it
        # never races a mid-iteration element.execute().
        config.bot.request_reload()

    @staticmethod
    def recalibrate_minimap():
        config.capture.calibrated = False
        while not config.capture.calibrated:
            time.sleep(timing.get('position_update'))
        config.gui.edit.minimap.redraw()

    @staticmethod
    def record_position():
        # config.player_pos can lag behind by a frame or more (it's only
        # updated when that tick's player-template match succeeds) — record
        # against a fresh detection instead, falling back to the cached
        # value only if the fresh match fails (e.g. mid-animation).
        fresh_pos = config.capture.get_fresh_player_pos()
        raw_pos = fresh_pos if fresh_pos is not None else config.player_pos

        pos = tuple(f'{round(i, 3):.3f}' for i in raw_pos)
        now = datetime.now().strftime('%I:%M:%S %p')
        config.gui.edit.record.add_entry(now, pos)
        print(f'\n[~] Recorded position ({pos[0]}, {pos[1]}) at {now}')
        time.sleep(0.6)

    @staticmethod
    def store_pets():
        if config.state_manager.state == BotState.ENABLED:
            print('\n[!] Cannot use "Store pets" while Auto Maple is enabled')
            return
        # Same order as the max-meso swap chain: pets are stored from town
        from src.game.town_menu import town_menu
        if not town_menu.is_in_town() and not config.notifier.travel_to_town('StorePets'):
            print('\n[!] Store pets: could not reach town')
            return
        print('\n[~] Storing pets via cash shop...')
        cash_shop.store_pets()

    @staticmethod
    def retrieve_pets():
        if config.state_manager.state == BotState.ENABLED:
            print('\n[!] Cannot use "Retrieve pets" while Auto Maple is enabled')
            return
        print('\n[~] Retrieving pets via cash shop...')
        cash_shop.retrieve_pets()

    @staticmethod
    def return_from_cash_storage():
        """Legacy method — kept for backward compatibility."""
        print('\n[~] Returning from cash storage...')
        operational_press('esc', 1, down_time=0.5)
        time.sleep(1.5)
        operational_press('enter', 2, down_time=0.5)
        time.sleep(5)

    @staticmethod
    def start_login():
        """Detect current login phase and run/resume the login flow.

        Multiple independent triggers can call this for the same login
        event (auto-login on state change, the F3 hotkey, notifier's
        disconnect-recovery handler) — the real duplicate-run guard is
        login_flow.start()'s lock, not anything checked here, since only
        that lock's check-and-spawn is atomic across threads.
        """
        if config.state_manager.state == BotState.ENABLED:
            print('\n[!] Cannot use "Login" while Auto Maple is enabled')
            return

        if login_flow.is_running():
            print('\n[!] Login flow already running, ignoring duplicate request')
            return

        print('\n[~] Starting login flow...')

        # Only set to LOGIN if not already in a login state.
        # This allows the flow to resume from the current screen
        # instead of restarting from scratch.
        if not config.state_manager.is_in_login_flow():
            config.state_manager.set_state(BotState.LOGIN)

        winsound.Beep(587, 200)     # D5
        winsound.Beep(784, 200)     # G5

        threading.Thread(target=Listener._run_login_flow, daemon=True).start()

    @staticmethod
    def _run_login_flow():
        """Wait for the server to be online, then run the guarded login flow."""
        from src.modules.server_monitor import server_monitor
        try:
            is_online = server_monitor.check_sea_online()
        except Exception:
            is_online = True  # Fallback on API errors

        if not is_online:
            print('\n[AutoLogin] MapleStorySEA is currently OFFLINE / under maintenance.')
            print('[~] Sitting patiently and waiting for servers to go online...')
            while not server_monitor.check_sea_online():
                time.sleep(15)
            print('\n[AutoLogin] Servers are now ONLINE! Proceeding with login flow...')
            time.sleep(5)  # Brief settle for servers to stabilize

        if not login_flow.start(on_complete=Listener._on_login_complete):
            print('\n[!] Login flow already running, ignoring duplicate request')

    @staticmethod
    def _on_login_complete(success: bool):
        """login_flow.start() callback: notify and auto-resume farming."""
        if success:
            print('\n[~] Login flow completed successfully')
            winsound.Beep(784, 200)     # G5
            winsound.Beep(988, 200)     # B5
            winsound.Beep(1175, 200)    # D6

            # Wait for character to load into game, then auto-start
            Listener._post_login_start()
        else:
            print('\n[!] Login flow failed')
            winsound.Beep(392, 500)     # G4 (low tone for failure)

    @staticmethod
    def _post_login_start(timeout: float = 30.0, poll: float = 1.0):
        """Wait for character to load in-game, then travel and start.

        Polls for the town menu expand icon (indicates the character is
        in a town and the game has fully loaded). Once detected, runs
        the full F5 flow: dailies → travel to bookmark → start routine.
        A character that logged out in a field never shows the town menu,
        so after the timeout it is sent back to town first.
        """
        if Listener._wait_in_town(timeout, poll):
            print('[~] Character is in town, running travel and start...')
            time.sleep(1.5)  # Brief settle before starting
            Listener._input_latency_test()
            Listener.travel_and_start()
            return

        print('[~] Not in town after loading -- returning to town first...')
        if config.notifier is None or not config.notifier.travel_to_town('PostLogin'):
            print('[!] Could not return to town, start manually with F5')
            return
        Listener._input_latency_test()
        Listener.travel_and_start()

    @staticmethod
    def _input_latency_test():
        """FUNKYTOWN_INPUT_BENCH=1: time Esc -> MENU window once, in town before farming."""
        from src.modules import input_latency
        input_latency.run_once_if_requested()

    @staticmethod
    def _wait_in_town(timeout: float, poll: float) -> bool:
        """Poll for the town menu, clearing login popups on the way."""
        from src.game.login_popups import login_popups
        from src.game.town_menu import town_menu

        print('[~] Waiting for game to load (town menu check)...')
        start = time.time()
        while time.time() - start < timeout:
            # website panel / "Union Stats reset" notices arrive as the map loads
            login_popups.dismiss_all()
            if town_menu.is_in_town():
                return True
            time.sleep(poll)
        login_popups.dismiss_all()  # travel needs the screen clear
        return False
