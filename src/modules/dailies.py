import time
import cv2
import interception

from src.common.vkeys import operational_click, operational_press
from src.common import config, utils

SCHEDULER_ICON = cv2.imread('assets/scheduler_icon.png', 0)
SCHEDULER_HEADER = cv2.imread('assets/scheduler_header.png', 0)
SCHEDULER_TEXT = cv2.imread('assets/scheduler_text.png', 0)
MENU_DAILY_GIFT = cv2.imread('assets/menu_daily_gift.png', 0)
DAILY_GIFT_CLAIM = cv2.imread('assets/daily_gift_claim.png', 0)
OK_BUTTON = cv2.imread('assets/ok_button.png', 0)
MENU_CHARACTER_HEADER = cv2.imread('assets/menu_character_header.png', 0)
UNION_RECEIVE_COINS = cv2.imread('assets/union_receive_coins.png', 0)
END_CHAT = cv2.imread('assets/end_chat.png', 0)
MAPLE_ADMIN = cv2.imread('assets/maple_admin.png', 0)

def start_dailies():
    print("\n[~] Starting dailies...")
    scheduler_header = None
    while not scheduler_header:
        toggle_scheduler()
        time.sleep(0.6)
        scheduler_header = utils.multi_match(config.capture.frame,
                                SCHEDULER_HEADER,
                                threshold=0.8)
        time.sleep(0.6)
    scheduler_header_pos = min(scheduler_header, key=lambda p: p[0])
    target = (
        round(scheduler_header_pos[0] + config.capture.window['left']),
        round(scheduler_header_pos[1] + config.capture.window['top'])
    )
    interception.move_to(target[0] + 200, target[1] + 75)
    time.sleep(0.6)
    interception.left_click(1)
    time.sleep(1)

    print("\n[~] Closing scheduler...")
    while scheduler_header:
        toggle_scheduler()
        time.sleep(0.6)
        scheduler_header = utils.multi_match(config.capture.frame,
                                SCHEDULER_HEADER,
                                threshold=0.8)
        time.sleep(0.6)

    time.sleep(1)
    print("\n[~] Dailies started.")
    time.sleep(1)

def complete_dailies():
    print("\n[~] Completing dailies...")
    scheduler_header = None
    while not scheduler_header:
        toggle_scheduler()
        time.sleep(0.6)
        scheduler_header = utils.multi_match(config.capture.frame,
                                SCHEDULER_HEADER,
                                threshold=0.8)
        time.sleep(0.6)
    scheduler_header_pos = min(scheduler_header, key=lambda p: p[0])
    target = (
        round(scheduler_header_pos[0] + config.capture.window['left']),
        round(scheduler_header_pos[1] + config.capture.window['top'])
    )
    interception.move_to(target[0] + 250, target[1] + 75)
    time.sleep(0.6)
    interception.left_click(1)
    time.sleep(2)

    scheduler_text = None
    retries = 3
    while not scheduler_text and retries > 0:
        scheduler_text = utils.multi_match(config.capture.frame,
                                SCHEDULER_TEXT,
                                threshold=0.8)
        retries -= 1
        time.sleep(0.6)
    if scheduler_text:
        print("\n[!] Found scheduler text. Completing dailies...")
        scheduler_text_pos = min(scheduler_text, key=lambda p: p[0])
        target = (
            round(scheduler_text_pos[0] + config.capture.window['left']),
            round(scheduler_text_pos[1] + config.capture.window['top'])
        )
        interception.move_to(target[0] - 50, target[1] + 40)
        time.sleep(1)
        interception.left_click(1)
        time.sleep(1)
        
        maple_admin = None
        retries = 5
        while not maple_admin and retries > 0:
            maple_admin = utils.multi_match(config.capture.frame,
                                    MAPLE_ADMIN,
                                    threshold=0.8)
            retries -= 1
            time.sleep(0.6)
        if maple_admin:
            # press enter
            operational_press('enter', 1, down_time=0.5)
            time.sleep(1)
    else:
        print("\n[!] Could not find scheduler text. Skipping daily completion.")

    print("\n[~] Closing scheduler...")
    while scheduler_header:
        toggle_scheduler()
        time.sleep(0.6)
        scheduler_header = utils.multi_match(config.capture.frame,
                                SCHEDULER_HEADER,
                                threshold=0.8)
        time.sleep(0.6)
    
    time.sleep(1)

    menu_daily_gift = None
    while not menu_daily_gift:
        operational_press('esc', 1, down_time=0.5)
        time.sleep(0.6)
        menu_daily_gift = utils.multi_match(config.capture.frame,
                                MENU_DAILY_GIFT,
                                threshold=0.9)
        time.sleep(0.6)
    menu_daily_gift_pos = min(menu_daily_gift, key=lambda p: p[0])
    target = (
        round(menu_daily_gift_pos[0] + config.capture.window['left']),
        round(menu_daily_gift_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')

    time.sleep(1)

    daily_gift_claim = None
    retries = 3
    while not daily_gift_claim and retries > 0:
        daily_gift_claim = utils.multi_match(config.capture.frame,
                                DAILY_GIFT_CLAIM,
                                threshold=0.8)
        retries -= 1
        time.sleep(0.6)
    if daily_gift_claim:
        print("\n[!] Found daily gift claim button. Claiming daily gift...")
        daily_gift_claim_pos = min(daily_gift_claim, key=lambda p: p[0])
        target = (
            round(daily_gift_claim_pos[0] + config.capture.window['left']),
            round(daily_gift_claim_pos[1] + config.capture.window['top'])
        )
        interception.move_to(target)
        time.sleep(1)
        interception.left_click(1)
        time.sleep(1)
        ok_button = None
        retries = 3
        while not ok_button and retries > 0:
            ok_button = utils.multi_match(config.capture.frame,
                                    OK_BUTTON,
                                    threshold=0.8)
            retries -= 1
            time.sleep(0.6)
        retries = 5
        while ok_button and retries > 0:
            ok_button_pos = min(ok_button, key=lambda p: p[0])
            target = (
                round(ok_button_pos[0] + config.capture.window['left']),
                round(ok_button_pos[1] + config.capture.window['top'])
            )
            interception.move_to(target)
            time.sleep(1)
            interception.left_click(1)
            time.sleep(1)
            interception.move_to(target[0], target[1] + 200)
            time.sleep(1)
            ok_button = utils.multi_match(config.capture.frame,
                                    OK_BUTTON,
                                    threshold=0.8)
            retries -= 1
        operational_press('esc', 1, down_time=0.5)
        time.sleep(1)
    else:
        print("\n[!] Could not find daily gift claim button. Skipping daily gift claim.")
        time.sleep(1)
    print("\n[~] Dailies completed.")
    time.sleep(1)


def toggle_scheduler():
    print("\n[~] Toggling scheduler...")
    scheduler_icon = utils.multi_match(config.capture.frame,
                                        SCHEDULER_ICON,
                                        threshold=0.8)
    while not scheduler_icon:
        scheduler_icon = utils.multi_match(config.capture.frame,
                                SCHEDULER_ICON,
                                threshold=0.9)
    menu_icon_pos = min(scheduler_icon, key=lambda p: p[0])
    target = (
        round(menu_icon_pos[0] + config.capture.window['left']),
        round(menu_icon_pos[1] + config.capture.window['top'])
    )
    interception.move_to(target)
    time.sleep(0.3)
    interception.left_click(1)
    time.sleep(0.3)
    interception.move_to(target[0], target[1] + 200)

def collect_union_coins():
    print("\n[~] Collecting union coins...")
    menu_character_header = None
    while not menu_character_header:
        operational_press('esc', 1, down_time=0.5)
        time.sleep(0.6)
        menu_character_header = utils.multi_match(config.capture.frame,
                                MENU_CHARACTER_HEADER,
                                threshold=0.8)
        time.sleep(0.6)
    menu_character_position = min(menu_character_header, key=lambda p: p[0])
    target = (
        round(menu_character_position[0] + config.capture.window['left']),
        round(menu_character_position[1] + config.capture.window['top'] + 125)
    )
    operational_click(target, button='left')
    time.sleep(0.3)

    union_receive_coins = None
    retries = 5
    while not union_receive_coins and retries > 0:
        union_receive_coins = utils.multi_match(config.capture.frame,
                                UNION_RECEIVE_COINS,
                                threshold=0.8)
        retries -= 1
        time.sleep(0.6)
    if not union_receive_coins:
        print("\n[!] Could not find union receive coins button. Skipping union coin collection.")
        time.sleep(1)
        operational_press('esc', 1, down_time=0.5)
        time.sleep(1)
        return

    union_receive_coins_pos = min(union_receive_coins, key=lambda p: p[0])
    target = (
        round(union_receive_coins_pos[0] + config.capture.window['left']),
        round(union_receive_coins_pos[1] + config.capture.window['top'])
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