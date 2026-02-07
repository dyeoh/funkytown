import os
import cv2
import interception
import time
from src.game.windows.game_pin import game_pin
from src.common import config, utils
from src.common.vkeys import operational_press
from src.game.windows.game_menu import game_menu

CHARACTER_SWITCH_HEADER = cv2.imread('assets/character_switch_header.png', 0)
YES_BUTTON = cv2.imread('assets/yes_button.png', 0)
NOW_LOADING = cv2.imread('assets/now_loading.png', 0)

# Character select slot layout offsets (pixels)
_PRESET_SLOT_WIDTH = 115    # Horizontal offset between preset slots
_PRESET_SLOT_Y_OFFSET = 100 # Vertical offset from header to character area

def _perform_swap(next_preset):
    """Execute the UI sequence to swap to the given preset."""
    config.gui.view.status._load_preset(next_preset)
    time.sleep(1)

    # Open game menu and click Change Character
    if not game_menu.click_change_character():
        print("[!] Could not click Change Character. Aborting swap.")
        return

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

    offset = next_preset - 1
    interception.move_to(target[0] + (_PRESET_SLOT_WIDTH * offset), target[1] + _PRESET_SLOT_Y_OFFSET)
    interception.left_click(2)

    yes_button = None
    while not yes_button:
        yes_button = utils.multi_match(config.capture.frame,
                                YES_BUTTON,
                                threshold=0.9)
        time.sleep(0.5)
    operational_press('enter', 1, down_time=0.5)

    game_pin.enter_pin()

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


def swap_character():
    if config.current_preset is None:
        print("[!] No preset selected. Cannot swap character.")
        return
    
    current_preset = config.current_preset
    print(f"[~] Swapping from preset {current_preset}")

    next_preset = None
    for offset in range(1, 5):
        i = ((current_preset - 1 + offset) % 4) + 1
        cmd_book_key = f'CMD_BOOK_{i}'
        routine_key = f'ROUTINE_{i}'
        if os.getenv(cmd_book_key) and os.getenv(routine_key) and i != current_preset:
            next_preset = i
            break
    
    if next_preset is None:
        print("[!] No other presets available. Cannot swap character.")
        return
    
    print(f"[~] Swapped to preset {next_preset}")
    _perform_swap(next_preset)


def swap_to_first():
    if config.current_preset is None:
        print("[!] No preset selected. Cannot swap character.")
        return
    
    if config.current_preset == 1:
        print("[!] Already on preset 1. No swap needed.")
        return
    
    print(f"[~] Swapping from preset {config.current_preset}")
    print("[~] Swapped to preset 1")
    _perform_swap(1)