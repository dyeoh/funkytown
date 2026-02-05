
import time
import cv2
import interception
import numpy as np

from src.common.vkeys import operational_click, operational_press
from src.common import config, utils


MENU_ICON = cv2.imread('assets/ui/game/quickslot/menu_icon.png', 0)
MENU_GUIDE_TEMPLATE = cv2.imread('assets/menu_guide.png', 0)
GUIDE_HENESYS = cv2.imread('assets/guide_henesys.png', 0)
BOOKMARK_ICON = cv2.imread('assets/icon_bookmark.png', 0)
BOOKMARK_HEADER = cv2.imread('assets/header_bookmark.png', 0)
MENU_ADVENTURE_HEADER = cv2.imread('assets/menu_adventure_header.png', 0)

def travel_henesys():
    print("Traveling to Henesys...")
    # menu_icon = utils.multi_match(config.capture.frame,
    #                                     MENU_ICON,
    #                                     threshold=0.8)
    # while not menu_icon:
    #     menu_icon = utils.multi_match(config.capture.frame,
    #                             MENU_ICON,
    #                             threshold=0.9)
    # menu_icon_pos = min(menu_icon, key=lambda p: p[0])
    # target = (
    #     round(menu_icon_pos[0] + config.capture.window['left']),
    #     round(menu_icon_pos[1] + config.capture.window['top'])
    # )
    # interception.move_to(target)
    # time.sleep(0.2)
    # interception.left_click(2)

    menu_guide = None
    while not menu_guide:
        operational_press('esc', 1, down_time=0.5)
        time.sleep(0.6)
        menu_guide = utils.multi_match(config.capture.frame,
                                MENU_GUIDE_TEMPLATE,
                                threshold=0.9)
        time.sleep(0.6)
    menu_guide_pos = min(menu_guide, key=lambda p: p[0])
    target = (
        round(menu_guide_pos[0] + config.capture.window['left']),
        round(menu_guide_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')

    time.sleep(0.3)
    guide_henesys = utils.multi_match(config.capture.frame,
                                        GUIDE_HENESYS,
                                        threshold=0.9)
    while not guide_henesys:
        guide_henesys = utils.multi_match(config.capture.frame,
                                GUIDE_HENESYS,
                                threshold=0.9)
    guide_henesys_pos = min(guide_henesys, key=lambda p: p[0])
    target = (
        round(guide_henesys_pos[0] + config.capture.window['left']),
        round(guide_henesys_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')

def travel_to_bookmark():
    print("Traveling to bookmark...")
    retries = 5
    menu_icon = utils.multi_match(config.capture.frame,
                                        MENU_ICON,
                                        threshold=0.8)
    while not menu_icon and retries > 0:
        menu_icon = utils.multi_match(config.capture.frame,
                                MENU_ICON,
                                threshold=0.9)
        time.sleep(0.5)
        retries -= 1
    menu_icon_pos = min(menu_icon, key=lambda p: p[0])
    target = (
        round(menu_icon_pos[0] + config.capture.window['left']),
        round(menu_icon_pos[1] + config.capture.window['top'])
    )
    interception.move_to(target)

    menu_adventure_header = None
    while not menu_adventure_header:
        operational_press('esc', 1, down_time=0.5)
        time.sleep(0.6)
        menu_adventure_header = utils.multi_match(config.capture.frame,
                                MENU_ADVENTURE_HEADER,
                                threshold=0.8)
        time.sleep(0.6)
    menu_adventure_position = min(menu_adventure_header, key=lambda p: p[0])
    target = (
        round(menu_adventure_position[0] + config.capture.window['left']),
        round(menu_adventure_position[1] + config.capture.window['top'] + 150)
    )
    operational_click(target, button='left')
    time.sleep(0.5)
    
    bookmark_header = utils.multi_match(config.capture.frame,
                        BOOKMARK_HEADER,
                        threshold=0.9)
    while not bookmark_header:
        click_bookmark()
        time.sleep(2)
        bookmark_header = utils.multi_match(config.capture.frame,
                                BOOKMARK_HEADER,
                                threshold=0.9)

    print("Header found clicking bookmark...")
    
    bookmark_header_pos = min(bookmark_header, key=lambda p: p[0])
    target = (
        round(bookmark_header_pos[0] + config.capture.window['left']),
        round(bookmark_header_pos[1] + config.capture.window['top'] + 32.5)
    )
    interception.move_to(target)
    interception.left_click(2)
    operational_press('enter', 1, down_time=0.5)

    time.sleep(1.5)

    menu_icon = None

    now = time.time()
    
    # while not map_loaded and time.time() - now < 7:
    #     print("Waiting for map to load...")
    #     frame = config.capture.frame
    #     height, width = frame.shape[:2]
    #     gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    #     if np.count_nonzero(gray < 15) / height / width < 0.05:
    #         map_loaded = True
    #         print("Map loaded.")
    #     time.sleep(0.1)

    while not menu_icon and time.time() - now < 7:
        print("Looking for menu icon...")
        menu_icon = utils.multi_match(config.capture.frame,
                                MENU_ICON,
                                threshold=0.8)
        time.sleep(0.5)
    print("Map loaded")


def click_bookmark():
    print("No header found clicking bookmark...")
    
    bookmark_icon = None
    while not bookmark_icon:
        bookmark_icon = utils.multi_match(config.capture.frame,
                                BOOKMARK_ICON,
                                threshold=0.8)
        time.sleep(2)

    bookmark_icon_pos = min(bookmark_icon, key=lambda p: p[0])
    target = (
        round(bookmark_icon_pos[0] + config.capture.window['left']),
        round(bookmark_icon_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')
    time.sleep(0.5)
    interception.move_to(target[0], target[1] - 100)
