"""Centralized template loading and detection thresholds for all modules."""

import os
from pathlib import Path

import cv2
import numpy as np
from maple_vision.assets.registry import AssetError, AssetRegistry, Decode

from src.common import utils
from src.detection.meso_cap import red_text

ASSETS_DIR = os.path.join(os.path.dirname(__file__), '../../assets')

# The game sprites legacy loads with load_game_asset. The manifest pins all of
# them, and the start-up check (game_asset_problems) verifies them. An id loaded
# here and not pinned would go in UNPINNED_GAME_ASSETS: read as before, unchecked.
PINNED_GAME_ASSETS = ('ui.cash_shop.inventory_cash_tab', 'ui.cash_shop.pet_unselected',
                      'ui.macro.btok_normal', 'ui.macro.btok_mouseover')
UNPINNED_GAME_ASSETS = ()

# The screenshot templates (files under assets/) legacy loads with load_template
# and the manifest pins by that name: every one of them that is in the
# repository. They come from the registry, and the start-up check
# (template_problems) verifies them. A crop whose catalog entry pins a game
# sprite is pinned by a second entry, <id>.legacy_crop (ADR-0005). The
# templates legacy asks for that are not in the repository are read as before
# and give None (docs/port-backlog.md).
PINNED_TEMPLATES = (
    'detection/buffs/dark_sight.png',
    'detection/lie_detector/starburst_text_edges.png',
    'detection/status/exposed.png',
    'pin/game/key_0.png', 'pin/game/key_1.png', 'pin/game/key_2.png', 'pin/game/key_3.png', 'pin/game/key_4.png',
    'pin/game/key_5.png', 'pin/game/key_6.png', 'pin/game/key_7.png', 'pin/game/key_8.png', 'pin/game/key_9.png',
    'pin/game/key_a.png', 'pin/game/key_b.png', 'pin/game/key_c.png', 'pin/game/key_d.png', 'pin/game/key_e.png',
    'pin/game/key_f.png', 'pin/game/key_g.png', 'pin/game/key_h.png', 'pin/game/key_i.png', 'pin/game/key_j.png',
    'pin/game/key_k.png', 'pin/game/key_l.png', 'pin/game/key_m.png', 'pin/game/key_n.png', 'pin/game/key_o.png',
    'pin/game/key_p.png', 'pin/game/key_q.png', 'pin/game/key_r.png', 'pin/game/key_s.png', 'pin/game/key_t.png',
    'pin/game/key_u.png', 'pin/game/key_v.png', 'pin/game/key_w.png', 'pin/game/key_x.png', 'pin/game/key_y.png',
    'pin/game/key_z.png',
    'pin/header.png', 'pin/key_1.png', 'pin/key_2.png', 'pin/key_case_game.png', 'pin/key_case_login.png',
    'pin/key_q.png', 'pin/key_q_upper.png',
    'ui/buttons/cancel.png', 'ui/buttons/ok.png', 'ui/buttons/yes.png',
    'ui/cash_shop/equipped_pet_cancel.png', 'ui/cash_shop/equipped_pet_confirm.png',
    'ui/cash_shop/storage_button.png', 'ui/cash_shop/storage_header.png',
    'ui/character/now_loading.png', 'ui/character/switch_header.png',
    'ui/daily/daily_gift_claim.png', 'ui/daily/maple_admin.png', 'ui/daily/scheduler_header.png',
    'ui/daily/scheduler_icon.png', 'ui/daily/scheduler_text.png',
    'ui/dialog/end_chat.png', 'ui/dialog/lie_detector_passed_text.png', 'ui/dialog/pin_rejected.png',
    'ui/dialog/revive.png', 'ui/dialog/unable_cc.png', 'ui/dialog/website_header.png',
    'ui/game/quickslot/menu_icon.png',
    'ui/game/window/ardent/ardent-okay.png', 'ui/game/window/ardent/ardent.png',
    'ui/inventory/expand.png', 'ui/inventory/header.png',
    'ui/menu/adventure_header.png', 'ui/menu/change_character.png', 'ui/menu/character_header.png', 'ui/menu/cs.png',
    'ui/menu/daily_gift.png', 'ui/menu/equip.png', 'ui/menu/guide.png', 'ui/menu/inventory.png', 'ui/menu/union.png',
    'ui/navigation/bookmark_header.png', 'ui/navigation/bookmark_icon.png', 'ui/navigation/guide_henesys.png',
    'ui/navigation/world_map_icon.png',
    'ui/storage/icon.png', 'ui/storage/max_meso.png', 'ui/storage/store_meso.png',
    'ui/town/quick_move.png',
    'ui/union/receive_coins.png', 'ui/union/window_tab.png',
)
# Pinned templates their callers read with cv2.imread, not with load_template
# (src/modules/bot.py, the da and viper command books): checked at start-up,
# but read as before, unchecked. bot.py also reads ui/menu/character_header.png
# and ui/game/quickslot/menu_icon.png directly; both are in PINNED_TEMPLATES
# already, so they are checked, but bot.py's own read of them is not.
PINNED_TEMPLATES_READ_DIRECTLY = (
    'detection/buffs/rune_buff.jpg', 'skills/demon_frenzy.png', 'skills/serpent_screw.png',
)

# Assets folder -> its AssetRegistry. Only a registry that was built is kept: a
# manifest missing or half-written at the first call is tried again at the next.
_REGISTRIES = {}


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

    A file under the shared assets tree that the asset manifest pins by this
    very name comes from maple_vision's AssetRegistry, once it has passed the
    manifest's checks, decoded with the same flag cv2.imread is given here: the
    same array. Anything else, and a pinned file that fails a check, is read as
    before; the start-up check (asset_problems) names the failure. Whatever
    goes wrong in the registry, the legacy read is the answer.
    """
    path = os.path.join(base_dir, filename) if base_dir else asset_path(filename)
    flag = 0 if grayscale else cv2.IMREAD_COLOR
    if not base_dir:
        template = _registry_template(filename, flag)
        if template is not None:
            return template
    template = cv2.imread(path, flag)
    if template is None and not quiet:
        print(f"[!] Warning: Failed to load template: {filename}")
    return template


def _registry_template(filename, flag: int) -> np.ndarray | None:
    """The pinned template at assets/<filename>, checked and decoded with flag; None to read it the legacy way."""
    registry, _reason = _asset_registry(ASSETS_DIR)
    if registry is None or not isinstance(filename, str):
        return None
    try:
        entry = registry.entry_for_file(filename)
        if entry is None:
            return None
        return registry.load(entry.id, decode=Decode(flag))
    except Exception:  # any failure falls back to what legacy always did; the start-up check names it
        return None


def load_game_asset(asset_id: str, quiet: bool = False) -> np.ndarray | None:
    """Load a game sprite extracted from the WZ data (assets/game/<id>.png, BGRA).

    The alpha channel is kept: the matcher uses it as a mask (utils._match_gray),
    so these match on the sprite alone, whatever is behind it in game.

    A sprite the asset manifest pins comes from maple_vision's AssetRegistry,
    once its file has passed the manifest's checks: the same array cv2.imread
    gives. Any other id, and a pinned sprite that fails a check, is read as
    before (a missing file warns and gives None); the start-up check
    (game_asset_problems) reports the failure. Whatever goes wrong in the
    registry, the legacy read is the answer: this never raises where the old
    loader did not.
    """
    registry, _reason = _asset_registry(ASSETS_DIR)
    if registry is not None:
        try:
            if _pins_game_sprite(registry, asset_id):
                return registry.load(asset_id)
        except Exception:  # any failure falls back to what legacy always did; the start-up check names it
            pass
    return _read_game_asset(asset_id, quiet)


def game_asset_problems() -> list[str]:
    """What is wrong with the pinned game sprites legacy uses, one line each; empty when all pass."""
    registry, reason = _asset_registry(ASSETS_DIR)
    if registry is None:
        return [reason]
    return _game_asset_problems(registry)


def template_problems() -> list[str]:
    """What is wrong with the pinned screenshot templates legacy uses, one line each; empty when all pass."""
    registry, reason = _asset_registry(ASSETS_DIR)
    if registry is None:
        return [reason]
    return _template_problems(registry)


def asset_problems() -> list[str]:
    """The start-up check: the game sprites' lines, then the templates', from one reading of the manifest."""
    registry, reason = _asset_registry(ASSETS_DIR)
    if registry is None:
        return [reason]
    return _game_asset_problems(registry) + _template_problems(registry)


def _game_asset_problems(registry: AssetRegistry) -> list[str]:
    """The lines for the pinned game sprites."""
    problems = []
    for asset_id in PINNED_GAME_ASSETS:
        if asset_id in registry and not _pins_game_sprite(registry, asset_id):
            # load_game_asset would read game/<id>.png unchecked; checking the other file proves nothing
            problems.append(f"Game asset {asset_id}: pinned at {registry.entry(asset_id).file}, "
                            f"but legacy reads game/{asset_id}.png")
    try:
        registry.require(PINNED_GAME_ASSETS)
    except AssetError as error:
        problems += [f"Game asset {problem}" for problem in error.problems]
    except Exception as error:  # reported, never raised: legacy carries on
        problems.append(f"Asset registry error: {type(error).__name__}: {error}")
    return problems


def _template_problems(registry: AssetRegistry) -> list[str]:
    """The lines for the pinned screenshot templates."""
    problems = []
    for filename in dict.fromkeys(PINNED_TEMPLATES + PINNED_TEMPLATES_READ_DIRECTLY):
        problems += _template_problem(registry, filename)
    return problems


def _template_problem(registry: AssetRegistry, filename: str) -> list[str]:
    """The lines for one pinned template: none when its file passes every check."""
    try:
        entry = registry.entry_for_file(filename)
        if entry is None:
            return [f"Template {filename}: not in the manifest"]
        registry.load(entry.id)
    except AssetError as error:
        return [f"Template {problem}" for problem in error.problems]
    except Exception as error:  # reported, never raised: legacy carries on
        return [f"Asset registry error: {type(error).__name__}: {error}"]
    return []


def _asset_registry(assets_dir: str) -> tuple[AssetRegistry | None, str]:
    """The registry of assets_dir's manifest, or None and why it could not be built.

    Any failure counts, not only a missing or invalid manifest: the caller then
    reads as legacy did, which is always safe. A failure is not kept.
    """
    registry = _REGISTRIES.get(assets_dir)
    if registry is not None:
        return registry, ''
    try:
        registry = AssetRegistry.from_dir(Path(assets_dir))
    except Exception as error:
        return None, f"Asset manifest unreadable: {type(error).__name__}: {error}"
    _REGISTRIES[assets_dir] = registry
    return registry, ''


def _pins_game_sprite(registry: AssetRegistry, asset_id) -> bool:
    """True when the manifest pins the very file legacy reads for asset_id (assets/game/<id>.png)."""
    if not isinstance(asset_id, str) or asset_id not in registry:
        return False
    return registry.entry(asset_id).file == f'game/{asset_id}.png'


def _read_game_asset(asset_id: str, quiet: bool) -> np.ndarray | None:
    """The legacy read of a game sprite, unchanged."""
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
    return utils.dhash(template, hash_size)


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

