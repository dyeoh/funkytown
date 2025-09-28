import time
import cv2
import interception

from src.modules.enter_pin import enter_pin
from src.common.vkeys import operational_press
from src.common import config, utils

STORAGE_ICON = cv2.imread('assets/storage_icon.png', 0)
TOWN_MENU_EXPAND = cv2.imread('assets/town_menu_expand.png', 0)
ADD_SLOTS_BUTTON = cv2.imread('assets/add_slots_button.png', 0)
NO_MESO_AVAILABLE = cv2.imread('assets/no_meso_available.png', 0)
EXIT_CASH_STORAGE_BUTTON = cv2.imread('assets/exit_cash_storage_button.png', 0)

def store_meso():
    print("\n[~] Storing mesos...")
    town_menu_expand = None
    retries = 3
    while not town_menu_expand and retries > 0:
        time.sleep(0.6)
        town_menu_expand = utils.multi_match(config.capture.frame,
                                TOWN_MENU_EXPAND,
                                threshold=0.8)
        retries -= 1
        time.sleep(0.6)
    
    if not town_menu_expand:
        print("[!] Could not find town menu expand button. Aborting meso storage.")
        return
    
    town_menu_expand_pos = min(town_menu_expand, key=lambda p: p[0])
    target = (
        round(town_menu_expand_pos[0] + config.capture.window['left']),
        round(town_menu_expand_pos[1] + config.capture.window['top'])
    )
    interception.move_to(target)
    time.sleep(0.3)
    interception.left_click(1)
    time.sleep(1)

    storage_icon = None
    retries = 3
    while not storage_icon and retries > 0:
        storage_icon = utils.multi_match(config.capture.frame,
                                STORAGE_ICON,
                                threshold=0.8)
        retries -= 1
        time.sleep(0.6)

    if not storage_icon:
        print("[!] Could not find storage icon. Aborting meso storage.")
        return
    
    storage_icon_pos = min(storage_icon, key=lambda p: p[0])
    target = (
        round(storage_icon_pos[0] + config.capture.window['left']),
        round(storage_icon_pos[1] + config.capture.window['top'])
    )
    interception.move_to(target)
    time.sleep(0.3)
    interception.left_click(1)
    time.sleep(1)

    enter_pin()

    add_slots_button = utils.multi_match(config.capture.frame, ADD_SLOTS_BUTTON, threshold=0.8)

    if not add_slots_button:
        print("[!] Could not find add slots button. Aborting meso storage.")
        return

    add_slots_button_pos = min(add_slots_button, key=lambda p: p[0])
    target = (
        round(add_slots_button_pos[0] + config.capture.window['left'] + 300),
        round(add_slots_button_pos[1] + config.capture.window['top'])
    )
    interception.move_to(target)
    time.sleep(0.3)
    interception.left_click(1)
    time.sleep(1)

    operational_press('enter', 1, down_time=0.5)
    time.sleep(1)

    no_meso_available = utils.multi_match(config.capture.frame, NO_MESO_AVAILABLE, threshold=0.8)

    if no_meso_available:
        print("[!] No mesos available for storage.")
        operational_press('esc', 1, down_time=0.5)
        time.sleep(0.5)
        operational_press('esc', 1, down_time=0.5)
        time.sleep(0.5)

    exit_cash_storage_button = utils.multi_match(config.capture.frame, EXIT_CASH_STORAGE_BUTTON, threshold=0.8)
    if exit_cash_storage_button:
        exit_cash_storage_button_pos = min(exit_cash_storage_button, key=lambda p: p[0])
        target = (
            round(exit_cash_storage_button_pos[0] + config.capture.window['left']),
            round(exit_cash_storage_button_pos[1] + config.capture.window['top'])
        )
        interception.move_to(target)
        time.sleep(0.5)
        interception.left_click(1)
        time.sleep(1)

    print("\n[~] Mesos stored.")
    time.sleep(1)