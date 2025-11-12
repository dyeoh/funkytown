import time
import cv2
import interception

from src.modules.enter_pin import enter_pin
from src.common.vkeys import operational_press
from src.common import config, utils

STORAGE_ICON = cv2.imread('assets/storage_icon.png', 0)
TOWN_MENU_EXPAND = cv2.imread('assets/town_menu_expand.png', 0)
STORE_MESO = cv2.imread('assets/store_meso_icon.png', 0)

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

    store_meso = utils.multi_match(config.capture.frame, STORE_MESO, threshold=0.8)

    if not store_meso:
        print("[!] Could not find store meso button. Aborting meso storage.")
        return

    store_meso_pos = min(store_meso, key=lambda p: p[0])
    target = (
        round(store_meso_pos[0] + config.capture.window['left']),
        round(store_meso_pos[1] + config.capture.window['top'])
    )
    interception.move_to(target)
    time.sleep(0.3)
    interception.left_click(1)
    time.sleep(1)

    operational_press('enter', 1, down_time=0.5)
    time.sleep(1)

    operational_press('esc', 1, down_time=0.5)

    print("\n[~] Mesos stored.")
    time.sleep(1)