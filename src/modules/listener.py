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

MENU_EQUIP_TEMPLATE = cv2.imread('assets/menu_equip.png', 0)
PET_UNSELECTED_TEMPLATE = cv2.imread('assets/pet_unselected.png', 0)
MENU_CS_TEMPLATE = cv2.imread('assets/menu_cs.png', 0)
MENU_CASH_STORAGE = cv2.imread('assets/menu_cash_storage.png', 0)
CASH_STORAGE_HEADER = cv2.imread('assets/cash_storage_header.png', 0)
CASH_INVENTORY_HEADER = cv2.imread('assets/inventory_header.png', 0)

MENU_INVENTORY_TEMPLATE = cv2.imread('assets/menu_inventory.png', 0)
INVENTORY_WINDOW_CASH = cv2.imread('assets/inventory_window_cash.png', 0)

INVENTORY_EXPAND = cv2.imread('assets/inventory_expand.png', 0)

class Listener(Configurable):
    DEFAULT_CONFIG = {
        'Start/stop': 'f12',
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
        print('\n[~] Storing pets, please wait...')
        Listener.unequip_pets()
        Listener.go_to_cash_storage()
        Listener.store_cash_storage()
        Listener.return_from_cash_storage()
        print('\n[~] Finished storing pets!')

    @staticmethod
    def retrieve_pets():
        if config.state_manager.state == BotState.ENABLED:
            print('\n[!] Cannot use "Retrieve pets" while Auto Maple is enabled')
            return
        print('\n[~] Retrieving pets, please wait...')
        Listener.go_to_cash_storage()
        Listener.retrieve_cash_storage()
        Listener.return_from_cash_storage()
        Listener.equip_pets()
        print('\n[~] Finished retrieving pets!')

    @staticmethod
    def unequip_pets():
        print('\n[~] Unequipping pets...')
        time.sleep(1)
        menu_equip = None
        while not menu_equip:
                operational_press('esc', 1, down_time=0.5)
                time.sleep(1)
                menu_equip = utils.multi_match(config.capture.frame,
                                        MENU_EQUIP_TEMPLATE,
                                        threshold=0.8)
                time.sleep(0.5)
        
        print('\n[~] Found equip menu...')
        menu_equip_pos = min(menu_equip, key=lambda p: p[0])
        target = (
            round(menu_equip_pos[0] + config.capture.window['left']),
            round(menu_equip_pos[1] + config.capture.window['top'])
        )
        operational_click(target, button='left')
        time.sleep(3)

        pet_unselected = utils.multi_match(config.capture.frame,
                                                PET_UNSELECTED_TEMPLATE,
                                                threshold=0.8)
        
        while not pet_unselected:
                pet_unselected = utils.multi_match(config.capture.frame,
                                                PET_UNSELECTED_TEMPLATE,
                                                threshold=0.8)
                time.sleep(0.5)
                
        print('\n[~] Found pet unselected...')
        pet_unselected_pos = min(pet_unselected, key=lambda p: p[0])
        target = (
            round(pet_unselected_pos[0] + config.capture.window['left']),
            round(pet_unselected_pos[1] + config.capture.window['top'])
        )
        operational_click(target, button='left')
        time.sleep(0.7)
        interception.move_to(target[0] - 205, target[1] + 95)
        time.sleep(0.7)
        interception.left_click(2)
        interception.move_to(target[0] - 105, target[1] + 95)
        time.sleep(0.7)
        interception.left_click(2)
        interception.move_to(target[0], target[1] + 95)
        time.sleep(0.7)
        interception.left_click(2)
        print('\n[~] Closing equip menu...')
        operational_press('esc', 1, down_time=0.5)
        time.sleep(2)
                

    @staticmethod
    def go_to_cash_storage():
        print('\n[~] Going to cash storage...')
        time.sleep(1)
        menu_cs = None
        while not menu_cs:
                operational_press('esc', 1, down_time=0.5)
                time.sleep(1)
                menu_cs = utils.multi_match(config.capture.frame,
                                        MENU_CS_TEMPLATE,
                                        threshold=0.8)
                time.sleep(0.5)
        print('\n[~] Found cash shop menu...')
        menu_cs_pos = min(menu_cs, key=lambda p: p[0])
        target = (
            round(menu_cs_pos[0] + config.capture.window['left']),
            round(menu_cs_pos[1] + config.capture.window['top'])
        )
        operational_click(target, button='left')

        menu_cash_storage = None
        while not menu_cash_storage:
            menu_cash_storage = utils.multi_match(config.capture.frame,
                                    MENU_CASH_STORAGE,
                                    threshold=0.9)
            time.sleep(0.5)
        
        menu_cash_storage_pos = min(menu_cash_storage, key=lambda p: p[0])
        target = (
            round(menu_cash_storage_pos[0] + config.capture.window['left']),
            round(menu_cash_storage_pos[1] + config.capture.window['top'])
        )
        operational_click(target, button='left')
        time.sleep(3)

    @staticmethod
    def store_cash_storage():
        print('\n[~] Storing pets in cash storage...')
        menu_inventory_header = None
        while not menu_inventory_header:
            menu_inventory_header = utils.multi_match(config.capture.frame,
                                    CASH_INVENTORY_HEADER,
                                    threshold=0.8)
            time.sleep(0.5)
        menu_cash_inventory_header_pos = min(menu_inventory_header, key=lambda p: p[0])
        target = (
            round(menu_cash_inventory_header_pos[0] + config.capture.window['left']),
            round(menu_cash_inventory_header_pos[1] + config.capture.window['top'])
        )
        time.sleep(2)
        interception.move_to(target[0] + 275, target[1] + 25)
        time.sleep(1.2)
        interception.left_click(1)
        time.sleep(1.2)
        interception.move_to(target[0], target[1] + 75)
        time.sleep(1.2)
        interception.left_click(1)
        time.sleep(1.2)
        
        # Get twin coupons count from settings (0-4)
        twin_coupons = int(config.gui.settings.pets.pet_settings.get('Twin coupons'))
        # Total items to select: twin_coupons + 3 pets in a 4-column grid
        total_items = twin_coupons + 3
        for i in range(total_items):
            interception.move_to(target[0] + (i * 45), target[1] + 120)
            time.sleep(0.1)
            interception.left_click(1)
            time.sleep(0.3)
        time.sleep(1)
        interception.move_to(target[0] + 125, target[1] + 65)
        time.sleep(1.2)
        interception.left_click(1)
        time.sleep(5)

    @staticmethod
    def retrieve_cash_storage():
        print('\n[~] Retrieving pets from cash storage...')
        menu_storage_header = None
        while not menu_storage_header:
                time.sleep(1)
                menu_storage_header = utils.multi_match(config.capture.frame,
                                        CASH_STORAGE_HEADER,
                                        threshold=0.8)
                time.sleep(0.5)
        
        print('\n[~] Found cash storage header...')
        menu_cash_storage_header_pos = min(menu_storage_header, key=lambda p: p[0])
        target = (
            round(menu_cash_storage_header_pos[0] + config.capture.window['left']),
            round(menu_cash_storage_header_pos[1] + config.capture.window['top'])
        )
        time.sleep(0.6)
        interception.move_to(target[0] + 675, target[1] + 30)
        interception.left_click(1)
        time.sleep(0.6)
        interception.move_to(target[0], target[1] + 75)
        interception.left_click(1)
        time.sleep(0.6)
        
        # Get twin coupons count from settings (0-4)
        twin_coupons = int(config.gui.settings.pets.pet_settings.get('Twin coupons'))
        # Total items to retrieve: twin_coupons + 3 pets
        total_items = twin_coupons + 3
        for i in range(total_items):
            interception.move_to(target[0] - 15 + (i * 50), target[1] + 125)
            interception.left_click(1)
            time.sleep(0.3)
        interception.move_to(target[0] + 100, target[1] + 65)
        interception.left_click(1)
        time.sleep(5)

    @staticmethod
    def equip_pets():
        print('\n[~] Equipping pets...')
        time.sleep(1)
        menu_inventory = None
        while not menu_inventory:
                operational_press('esc', 1, down_time=0.5)
                time.sleep(1)
                menu_inventory = utils.multi_match(config.capture.frame,
                                        MENU_INVENTORY_TEMPLATE,
                                        threshold=0.8)
                time.sleep(0.5)
        
       
        print('\n[~] Found inventory menu...')
        menu_inventory_pos = min(menu_inventory, key=lambda p: p[0])
        target = (
            round(menu_inventory_pos[0] + config.capture.window['left']),
            round(menu_inventory_pos[1] + config.capture.window['top'])
        )
        operational_click(target, button='left')
        time.sleep(3)

        inventory_expand = utils.multi_match(config.capture.frame,
                                                INVENTORY_EXPAND,
                                                threshold=0.8)
        
        while not inventory_expand:
                inventory_expand = utils.multi_match(config.capture.frame,
                                                INVENTORY_EXPAND,
                                                threshold=0.8)
                time.sleep(0.5)
        
        inventory_expand_pos = min(inventory_expand, key=lambda p: p[0])
        target = (
            round(inventory_expand_pos[0] + config.capture.window['left']),
            round(inventory_expand_pos[1] + config.capture.window['top'])
        )
        operational_click(target, button='left')
        time.sleep(3)

        inventory_window_cash = utils.multi_match(config.capture.frame,
                                                INVENTORY_WINDOW_CASH,
                                                threshold=0.8)
        if inventory_window_cash:
            print('\n[~] Found inventory window cash...')
            inventory_window_cash_pos = min(inventory_window_cash, key=lambda p: p[0])
            target = (
                round(inventory_window_cash_pos[0] + config.capture.window['left']),
                round(inventory_window_cash_pos[1] + config.capture.window['top'])
            )
            operational_click(target, button='left')
            time.sleep(1)
            
            # Get twin coupons count to offset pet positions
            twin_coupons = int(config.gui.settings.pets.pet_settings.get('Twin coupons'))
            # Inventory is a "grid of grids" - each mini-grid is 4 columns
            # There's spacing within a grid, and larger gap between grids
            col_spacing = 36       # Spacing between slots within a 4-col grid
            grid_spacing = 10      # Extra gap between each 4-col grid section
            grid_width = 4         # 4 columns per mini-grid
            base_x = target[0] - 548  # Offset from Cash tab to first slot (adjusted left for center)
            base_y = target[1] + 75   # Offset from Cash tab to first item row (adjusted down for center)
            for i in range(3):
                slot_index = twin_coupons + i
                grid_num = slot_index // grid_width    # Which 4-col grid (0, 1, 2...)
                col_in_grid = slot_index % grid_width  # Column within that grid (0-3)
                x_pos = base_x + (grid_num * (grid_width * col_spacing + grid_spacing)) + (col_in_grid * col_spacing)
                interception.move_to(x_pos, base_y)
                interception.left_click(2)
                time.sleep(2.3)
            time.sleep(1)
            print('\n[~] Closing equip menu...')
            operational_press('esc', 1, down_time=0.5)
            time.sleep(2)

    @staticmethod
    def return_from_cash_storage():
        print('\n[~] Returning from cash storage...')
        operational_press('esc', 1, down_time=0.5)
        time.sleep(1.5)
        operational_press('enter', 2, down_time=0.5)
        time.sleep(5)