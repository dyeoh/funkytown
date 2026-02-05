import os
import cv2
import interception
import numpy as np
import time
from src.modules.enter_pin import enter_pin
from src.common import config, utils
from src.common.vkeys import operational_click, operational_press

MENU_ICON = cv2.imread('assets/ui/game/quickslot/menu_icon.png', 0)
MENU_CHANGE_CHARACTER = cv2.imread('assets/menu_change_character.png', 0)
CHARACTER_SWITCH_HEADER = cv2.imread('assets/character_switch_header.png', 0)
PASSWORD_HEADER = cv2.imread('assets/password_header.png', 0)
YES_BUTTON = cv2.imread('assets/yes_button.png', 0)
NOW_LOADING = cv2.imread('assets/now_loading.png', 0)

def swap_character():
    if config.current_preset is None:
        print("[!] No preset selected. Cannot swap character.")
        return
    
    current_preset = config.current_preset
    print(f"[~] Swapping from preset {current_preset}")

    # Find the next available preset (excluding current one)
    next_preset = None
    
    # Start checking from the next preset after current
    for offset in range(1, 5):  # Check next 1, 2, 3, 4 positions
        i = ((current_preset - 1 + offset) % 4) + 1  # Cycle through 1, 2, 3, 4
        
        cmd_book_key = f'CMD_BOOK_{i}'
        routine_key = f'ROUTINE_{i}'
        
        if os.getenv(cmd_book_key) and os.getenv(routine_key) and i != current_preset:
            next_preset = i
            break
    
    if next_preset is None:
        print("[!] No other presets available. Cannot swap character.")
        return
    
    print(f"[~] Swapped to preset {next_preset}")
    
    config.gui.view.status._load_preset(next_preset)  # Update the status display

    time.sleep(1)

    menu_icon = utils.multi_match(config.capture.frame,
                                        MENU_ICON,
                                        threshold=0.8)
    while not menu_icon:
        menu_icon = utils.multi_match(config.capture.frame,
                                MENU_ICON,
                                threshold=0.9)
        time.sleep(0.5)
    menu_icon_pos = min(menu_icon, key=lambda p: p[0])
    target = (
        round(menu_icon_pos[0] + config.capture.window['left']),
        round(menu_icon_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')

    change_char = None
    while not change_char:
        change_char = utils.multi_match(config.capture.frame,
                                MENU_CHANGE_CHARACTER,
                                threshold=0.9)
        time.sleep(0.5)
    change_char_pos = min(change_char, key=lambda p: p[0])
    target = (
        round(change_char_pos[0] + config.capture.window['left']),
        round(change_char_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')

    character_switch_header = None
    while not character_switch_header:
        character_switch_header = utils.multi_match(config.capture.frame,
                                CHARACTER_SWITCH_HEADER,
                                threshold=0.9)
        time.sleep(0.5)
    character_switch_header_pos = min(character_switch_header, key=lambda p: p[0])
    target = (
        round(character_switch_header_pos[0] + config.capture.window['left']),
        round(character_switch_header_pos[1] + config.capture.window['top'])
    )

    offset = next_preset - 1  # 0 for preset 1, 1 for preset 2, 2 for preset 3, 3 for preset 4
    interception.move_to(target[0] + (115 * offset), target[1] + 100)
    interception.left_click(2)

    yes_button = None
    while not yes_button:
        yes_button = utils.multi_match(config.capture.frame,
                                YES_BUTTON,
                                threshold=0.9)
        time.sleep(0.5)
    operational_press('enter', 1, down_time=0.5)

    enter_pin()

    now_loading = utils.multi_match(config.capture.frame,
                                        NOW_LOADING,
                                        threshold=0.8)
    while now_loading:
        now_loading = utils.multi_match(config.capture.frame,
                                NOW_LOADING,
                                threshold=0.8)
        time.sleep(0.5)

    print("[~] Character swap complete.")

    time.sleep(1)


def swap_to_first():
    if config.current_preset is None:
        print("[!] No preset selected. Cannot swap character.")
        return
    
    if config.current_preset == 1:
        print("[!] Already on preset 1. No swap needed.")
        return
    
    current_preset = config.current_preset
    print(f"[~] Swapping from preset {current_preset}")

    # Find the next available preset (excluding current one)
    next_preset = 1
    
    print(f"[~] Swapped to preset {next_preset}")
    
    config.gui.view.status._load_preset(next_preset)  # Update the status display

    time.sleep(1)

    menu_icon = utils.multi_match(config.capture.frame,
                                        MENU_ICON,
                                        threshold=0.8)
    while not menu_icon:
        menu_icon = utils.multi_match(config.capture.frame,
                                MENU_ICON,
                                threshold=0.9)
        time.sleep(0.5)
    menu_icon_pos = min(menu_icon, key=lambda p: p[0])
    target = (
        round(menu_icon_pos[0] + config.capture.window['left']),
        round(menu_icon_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')

    change_char = None
    while not change_char:
        change_char = utils.multi_match(config.capture.frame,
                                MENU_CHANGE_CHARACTER,
                                threshold=0.9)
        time.sleep(0.5)
    change_char_pos = min(change_char, key=lambda p: p[0])
    target = (
        round(change_char_pos[0] + config.capture.window['left']),
        round(change_char_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')

    character_switch_header = None
    while not character_switch_header:
        character_switch_header = utils.multi_match(config.capture.frame,
                                CHARACTER_SWITCH_HEADER,
                                threshold=0.9)
        time.sleep(0.5)
    character_switch_header_pos = min(character_switch_header, key=lambda p: p[0])
    target = (
        round(character_switch_header_pos[0] + config.capture.window['left']),
        round(character_switch_header_pos[1] + config.capture.window['top'])
    )

    offset = next_preset - 1  # 0 for preset 1, 1 for preset 2, 2 for preset 3, 3 for preset 4
    interception.move_to(target[0] + (115 * offset), target[1] + 100)
    interception.left_click(2)

    yes_button = None
    while not yes_button:
        yes_button = utils.multi_match(config.capture.frame,
                                YES_BUTTON,
                                threshold=0.9)
        time.sleep(0.5)
    operational_press('enter', 1, down_time=0.5)

    enter_pin()

    now_loading = utils.multi_match(config.capture.frame,
                                        NOW_LOADING,
                                        threshold=0.8)
    while now_loading:
        now_loading = utils.multi_match(config.capture.frame,
                                NOW_LOADING,
                                threshold=0.8)
        time.sleep(0.5)

    print("[~] Character swap complete.")

    time.sleep(1)