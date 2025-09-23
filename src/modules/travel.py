
import time
import cv2

from src.common.vkeys import operational_click
from src.common import config, utils


MENU_ICON = cv2.imread('assets/menu_icon.png', 0)
MENU_GUIDE_TEMPLATE = cv2.imread('assets/menu_guide.png', 0)
GUIDE_HENESYS = cv2.imread('assets/guide_henesys.png', 0)

def travel_henesys():
    print("Traveling to Henesys...")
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
    time.sleep(1)

    menu_guide = utils.multi_match(config.capture.frame,
                                        MENU_GUIDE_TEMPLATE,
                                        threshold=0.9)
    while not menu_guide:
        menu_guide = utils.multi_match(config.capture.frame,
                                MENU_GUIDE_TEMPLATE,
                                threshold=0.9)
        time.sleep(0.5)
    
    menu_guide_pos = min(menu_guide, key=lambda p: p[0])
    target = (
        round(menu_guide_pos[0] + config.capture.window['left']),
        round(menu_guide_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')
    time.sleep(1)

    guide_henesys = utils.multi_match(config.capture.frame,
                                        GUIDE_HENESYS,
                                        threshold=0.9)
    while not guide_henesys:
        guide_henesys = utils.multi_match(config.capture.frame,
                                GUIDE_HENESYS,
                                threshold=0.9)
        time.sleep(0.5)
    guide_henesys_pos = min(guide_henesys, key=lambda p: p[0])
    target = (
        round(guide_henesys_pos[0] + config.capture.window['left']),
        round(guide_henesys_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')


