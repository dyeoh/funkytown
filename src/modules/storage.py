import time

from src.game.windows.game_pin import game_pin
from src.game.windows.town_menu import town_menu
from src.common.vkeys import operational_press, operational_click
from src.common import config, utils
from src.common.templates import load_template

STORE_MESO = load_template('store_meso_icon.png')

def store_meso():
    print("\n[~] Storing mesos...")

    # Open town menu sidebar and click Storage
    if not town_menu.click_storage():
        print("[!] Could not open Storage via town menu. Aborting meso storage.")
        return

    time.sleep(1)

    game_pin.enter_pin()

    store_meso_matches = utils.multi_match(config.capture.frame, STORE_MESO, threshold=0.8)

    if not store_meso_matches:
        print("[!] Could not find store meso button. Aborting meso storage.")
        return

    store_meso_pos = min(store_meso_matches, key=lambda p: p[0])
    target = (
        round(store_meso_pos[0] + config.capture.window['left']),
        round(store_meso_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')
    time.sleep(1)

    operational_press('enter', 1, down_time=0.5)
    time.sleep(1)

    operational_press('esc', 1, down_time=0.5)

    print("\n[~] Mesos stored.")
    time.sleep(1)