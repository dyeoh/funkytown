"""Centralized template loading for all modules."""
import cv2
import os

ASSETS_DIR = os.path.join(os.path.dirname(__file__), '../../assets')

def asset_path(filename):
    return os.path.join(ASSETS_DIR, filename)

REVIVE_TEMPLATE = cv2.imread(asset_path('revive_template.png'), 0)
ARDENT_TEMPLATE = cv2.imread(asset_path('ardent.png'), 0)
TOWN_MENU_EXPAND = cv2.imread(asset_path('town_menu_expand.png'), 0)
EXPOSED_TEMPLATE = cv2.imread(asset_path('exposed.png'), 0)
WORLD_MAP_ICON = cv2.imread(asset_path('world_map_icon.png'), 0)
MAX_MESO = cv2.imread(asset_path('max_meso.png'), 0)
END_CHAT_TEMPLATE = cv2.imread(asset_path('end_chat.png'), 0)
UNABLE_CC_TEMPLATE = cv2.imread(asset_path('unable_cc.png'), 0)
# Add others as needed
