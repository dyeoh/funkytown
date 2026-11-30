"""Centralized template loading and detection thresholds for all modules."""

import os

import cv2
import numpy as np

from src.detection.meso_cap import red_text

ASSETS_DIR = os.path.join(os.path.dirname(__file__), '../../assets')


#############################
#    Detection Thresholds   #
#############################
class Thresholds:
    """
    Centralized detection thresholds for template matching.
    Adjust these values to tune detection sensitivity.
    """
    # UI Elements (higher = stricter matching)
    REVIVE: float = 0.75
    ARDENT_BUTTON: float = 0.75
    ARDENT_OKAY: float = 0.75
    MENU_ICON: float = 0.90
    END_CHAT: float = 0.75
    UNABLE_CC: float = 0.50
    # Max-meso red message: see meso_cap.MESO_HIT_SCORE / MESO_CONFIRM_HITS

    # Minimap Elements
    RUNE: float = 0.90
    OTHER_PLAYER: float = 0.50

    # Rune Solver
    RUNE_BUFF: float = 0.90

    # Consumable Buff Icons
    WEALTH_BUFF: float = 0.80
    UNION_MESO_BUFF: float = 0.80

    # Per-window UI elements (migrated from scattered per-file _TH_* constants)
    CASH_SHOP_TAB: float = 0.85
    GAME_MENU_BUTTON: float = 0.85
    GAME_PIN_CASE: float = 0.85
    WORLD_MAP_HEADER: float = 0.90
    GAME_GUIDE_DESTINATION: float = 0.90

    # General defaults
    DEFAULT: float = 0.80
    STRICT: float = 0.95
    LOOSE: float = 0.60


# Singleton instance for easy access
thresholds = Thresholds()


#############################
#      Asset Loading        #
#############################
def asset_path(filename: str) -> str:
    """Get full path to an asset file."""
    return os.path.join(ASSETS_DIR, filename)


def load_template(filename: str, grayscale: bool = True,
                  quiet: bool = False, base_dir: str | None = None) -> np.ndarray | None:
    """
    Safely load a template image with error handling.

    :param filename: Name of the asset file
    :param grayscale: Whether to load as grayscale (default True)
    :param quiet: If True, suppress the warning when file is missing
    :param base_dir: Directory to resolve filename against (default ASSETS_DIR).
                     Pass a module-local assets dir (e.g. src/login/assets) for
                     templates that don't live under the shared assets tree.
    :return: Loaded template or None if failed
    """
    path = os.path.join(base_dir, filename) if base_dir else asset_path(filename)
    flag = 0 if grayscale else cv2.IMREAD_COLOR
    template = cv2.imread(path, flag)
    if template is None and not quiet:
        print(f"[!] Warning: Failed to load template: {filename}")
    return template


def load_game_asset(asset_id: str, quiet: bool = False) -> np.ndarray | None:
    """Load a game sprite extracted from the WZ data (assets/game/<id>.png, BGRA).

    The alpha channel is kept: the matcher uses it as a mask (utils._match_gray),
    so these match on the sprite alone, whatever is behind it in game.
    """
    template = cv2.imread(asset_path(f'game/{asset_id}.png'), cv2.IMREAD_UNCHANGED)
    if template is None and not quiet:
        print(f"[!] Warning: Failed to load game asset: {asset_id}")
    return template


#############################
#    Template Definitions   #
#############################
# UI Templates
REVIVE_TEMPLATE = load_template('ui/dialog/revive.png')
ARDENT_TEMPLATE = load_template('ui/game/window/ardent/ardent.png')
TOWN_QUICK_MOVE = load_template('ui/town/quick_move.png')
EXPOSED_TEMPLATE = load_template('detection/status/exposed.png')
WORLD_MAP_ICON = load_template('ui/navigation/world_map_icon.png')
MAX_MESO = load_template('ui/storage/max_meso.png')
END_CHAT_TEMPLATE = load_template('ui/dialog/end_chat.png')


# Redness map of the color template for meso_cap.match_banner, kept at module
# level so scale_template's id()-keyed cache stays warm.
_MAX_MESO_BGR = load_template('ui/storage/max_meso.png', grayscale=False, quiet=True)
MAX_MESO_RED = None if _MAX_MESO_BGR is None else red_text(_MAX_MESO_BGR)

# The "You have successfully passed the Lie Detector test" notice: the game's own OK
# button sprite (UI/UIWindow2.img/Macro/btOK, BGRA, normal + mouseOver) and the first
# text line, captured at client pixels (Maple 2026-11-30 03:27; the text is drawn at
# run time, so it is not in the WZ data).
LIE_DETECTOR_OK_SPRITES = [t for t in (load_game_asset('ui.macro.btok_normal', quiet=True),
                                       load_game_asset('ui.macro.btok_mouseover', quiet=True)) if t is not None]
LIE_DETECTOR_PASSED_TEXT = load_template('ui/dialog/lie_detector_passed_text.png', grayscale=False, quiet=True)
UNABLE_CC_TEMPLATE = load_template('ui/dialog/unable_cc.png')
MENU_ICON = load_template('ui/game/quickslot/menu_icon.png')

# Consumable buff icons (quiet=True: templates captured from live game, may not exist yet)
WEALTH_BUFF = load_template('detection/buffs/wealth_buff.png', quiet=True)
UNION_MESO_BUFF = load_template('detection/buffs/union_meso_buff.png', quiet=True)


def get_loaded_templates() -> dict[str, bool]:
    """
    Check which templates loaded successfully.
    Useful for health checks at startup.

    :return: Dictionary of template names and their load status
    """
    return {
        'revive_template': REVIVE_TEMPLATE is not None,
        'ardent': ARDENT_TEMPLATE is not None,
        'town_quick_move': TOWN_QUICK_MOVE is not None,
        'exposed': EXPOSED_TEMPLATE is not None,
        'world_map_icon': WORLD_MAP_ICON is not None,
        'max_meso': MAX_MESO is not None,
        'end_chat': END_CHAT_TEMPLATE is not None,
        'unable_cc': UNABLE_CC_TEMPLATE is not None,
        'menu_icon': MENU_ICON is not None,
        'wealth_buff': WEALTH_BUFF is not None,
        'union_meso_buff': UNION_MESO_BUFF is not None,
    }


#############################
#  Perceptual Hash Cache    #
#############################
def _compute_dhash(template, hash_size=8):
    """Compute dHash for a grayscale template. Returns None if template is None."""
    if template is None:
        return None
    resized = cv2.resize(template, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    diff = resized[:, 1:] > resized[:, :-1]
    return sum(1 << i for i, v in enumerate(diff.flatten()) if v)


# Pre-computed dHash values for UI presence detection.
# Used by notifier for fast binary "is this element present?" checks
# instead of full template matching (~10-20x faster).
REVIVE_HASH = _compute_dhash(REVIVE_TEMPLATE)
END_CHAT_HASH = _compute_dhash(END_CHAT_TEMPLATE)
UNABLE_CC_HASH = _compute_dhash(UNABLE_CC_TEMPLATE)


def reload_template(filename: str, grayscale: bool = True) -> np.ndarray | None:
    """Reload a template from disk without restarting the bot.

    Useful for iterating on templates during development.
    Updates the module-level variable if it matches a known template name.

    Returns:
        The reloaded template array, or None if file not found
    """
    template = load_template(filename, grayscale=grayscale)
    if template is not None:
        print(f"[Templates] Reloaded: {filename}")
    return template


def verify_templates() -> bool:
    """
    Verify all critical templates are loaded.

    :return: True if all critical templates loaded, False otherwise
    """
    critical = [REVIVE_TEMPLATE, ARDENT_TEMPLATE]
    return all(t is not None for t in critical)

