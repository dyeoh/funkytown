import os
import cv2
import interception
import numpy as np
import time
from src.common import config, utils
from src.common.vkeys import operational_click, operational_press

PASSWORD_HEADER = cv2.imread('assets/password_header.png', 0)
YES_BUTTON = cv2.imread('assets/yes_button.png', 0)
KEY_1 = cv2.imread('assets/key_1.png', 0)
KEY_2 = cv2.imread('assets/key_2.png', 0)
KEY_CASE = cv2.imread('assets/key_case.png', 0)
KEY_Q = cv2.imread('assets/key_q.png', 0)
KEY_Q_UPPER = cv2.imread('assets/key_q_upper.png', 0)

SECOND_PASSWORD = os.getenv('2ND_PASSWORD', '1111')

def enter_pin():
    password_header = None
    while not password_header:
        password_header = utils.multi_match(config.capture.frame,
                                PASSWORD_HEADER,
                                threshold=0.9)
        time.sleep(0.5)
    password_header_pos = min(password_header, key=lambda p: p[0])
    password_target = (
        round(password_header_pos[0] + config.capture.window['left']),
        round(password_header_pos[1] + config.capture.window['top'])
    )
    interception.move_to(password_target[0], password_target[1])

    time.sleep(0.3)

    for char in SECOND_PASSWORD:
        if char.isdigit():
            if(char == "1"):
                key_template = KEY_1
            elif(char == "2"):
                key_template = KEY_2
            else:
                key_template = KEY_1

            key_pos = None
            while not key_pos:
                key_pos = utils.multi_match(config.capture.frame,
                                        key_template,
                                        threshold=0.9)
                time.sleep(0.6)
            key_pos = min(key_pos, key=lambda p: p[0])
            target = (
                round(key_pos[0] + config.capture.window['left']),
                round(key_pos[1] + config.capture.window['top'])
            )
            operational_click(target, button='left')
            time.sleep(0.2)
            interception.move_to(password_target)
            time.sleep(0.6)
        elif char.isalpha():
            if char.islower():
                key_template = KEY_Q
            else:
                key_template = KEY_Q_UPPER
            #Uppercase handling
            if(char.isupper()):
                case_template = KEY_CASE
                press_key(case_template)
                interception.move_to(password_target)
                time.sleep(0.6)
            #press key
            press_key(key_template)
            interception.move_to(password_target)
            time.sleep(0.6)
            #revert to lower
            if(char.isupper()):
                case_template = KEY_CASE
                press_key(case_template)
                interception.move_to(password_target)
                time.sleep(0.6)
    operational_press('enter', 1, down_time=0.5)
    time.sleep(1)

def press_key(key_template):
    key_pos = None
    while not key_pos:
        key_pos = utils.multi_match(config.capture.frame,
                                key_template,
                                threshold=0.9)
        time.sleep(0.6)
    key_pos = min(key_pos, key=lambda p: p[0])
    target = (
        round(key_pos[0] + config.capture.window['left']),
        round(key_pos[1] + config.capture.window['top'])
    )
    operational_click(target, button='left')
    time.sleep(0.2)