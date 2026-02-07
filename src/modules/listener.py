"""A keyboard listener to track user inputs."""

import time
import threading
import winsound
import keyboard as kb
import cv2
import interception
from src.modules.dailies import start_dailies
from src.modules.travel import travel_to_bookmark
from src.common.interfaces import Configurable
from src.common import config, utils
from src.common.bot_state import BotState
from src.common.timing import timing, adaptive_sleep
from datetime import datetime
from src.common.vkeys import operational_press, operational_click
from src.modules.character_swap import swap_character
from src.game.windows import cash_shop_window

class Listener(Configurable):
    DEFAULT_CONFIG = {
        'Start/stop': 'f10',
        'Reload routine': 'f6',
        'Record position': 'f7',
        'Store pets': 'f8',
        'Retrieve pets': 'f9',
        'Travel and start': 'f5',
        'Swap next character': 'f4'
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
                if kb.is_pressed(self.config['Start/stop']):
                    Listener.toggle_enabled()
                elif kb.is_pressed(self.config['Reload routine']):
                    Listener.reload_routine()
                elif self.restricted_pressed('Record position'):
                    Listener.record_position()
                elif self.restricted_pressed('Store pets'):
                    Listener.store_pets()
                elif self.restricted_pressed('Retrieve pets'):
                    Listener.retrieve_pets()
                elif self.restricted_pressed('Travel and start'):
                    start_dailies()
                    travel_to_bookmark()
                    time.sleep(1.5)
                    Listener.toggle_enabled()
                elif self.restricted_pressed('Swap next character'):
                    swap_character()
            # Adaptive polling interval
            time.sleep(timing.get('position_update'))

    def restricted_pressed(self, action):
        """Returns whether the key bound to ACTION is pressed only if the bot is disabled."""

        if kb.is_pressed(self.config[action]):
            if config.state_manager.state != BotState.ENABLED:
                return True
            now = time.time()
            if now - self.block_time > Listener.BLOCK_DELAY:
                print(f"\n[!] Cannot use '{action}' while Auto Maple is enabled")
                self.block_time = now
        return False

    @staticmethod
    def toggle_enabled():
        """Resumes or pauses the current routine. Plays a sound to notify the user."""

        config.bot.rune_active = False

        if config.state_manager.state != BotState.ENABLED:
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
        config.capture.force_recalibrate = True
        Listener.recalibrate_minimap()

        config.routine.load(config.routine.path)

        winsound.Beep(523, 200)     # C5
        winsound.Beep(659, 200)     # E5
        winsound.Beep(784, 200)     # G5

    @staticmethod
    def recalibrate_minimap():
        config.capture.calibrated = False
        while not config.capture.calibrated:
            time.sleep(timing.get('position_update'))
        config.gui.edit.minimap.redraw()

    @staticmethod
    def record_position():
        pos = tuple('{:.3f}'.format(round(i, 3)) for i in config.player_pos)
        now = datetime.now().strftime('%I:%M:%S %p')
        config.gui.edit.record.add_entry(now, pos)
        print(f'\n[~] Recorded position ({pos[0]}, {pos[1]}) at {now}')
        time.sleep(0.6)

    @staticmethod
    def store_pets():
        if config.state_manager.state == BotState.ENABLED:
            print('\n[!] Cannot use "Store pets" while Auto Maple is enabled')
            return
        print('\n[~] Storing pets via cash shop...')
        cash_shop_window.store_pets()

    @staticmethod
    def retrieve_pets():
        if config.state_manager.state == BotState.ENABLED:
            print('\n[!] Cannot use "Retrieve pets" while Auto Maple is enabled')
            return
        print('\n[~] Retrieving pets via cash shop...')
        cash_shop_window.retrieve_pets()

    @staticmethod
    def return_from_cash_storage():
        """Legacy method — kept for backward compatibility."""
        print('\n[~] Returning from cash storage...')
        operational_press('esc', 1, down_time=0.5)
        time.sleep(1.5)
        operational_press('enter', 2, down_time=0.5)
        time.sleep(5)