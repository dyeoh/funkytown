"""Frozen copy of the legacy game-sprite loader, for the asset registry parity tests.

Verbatim from ``src/common/templates.py`` at ``legacy-baseline`` (``asset_path`` and
``load_game_asset``), with the assets folder passed in so a test can point both sides at
the same folder. Do not change it: it is what the adapter must equal.
"""

import os

import cv2


def asset_path(assets_dir, filename):
    """Get full path to an asset file."""
    return os.path.join(assets_dir, filename)


def load_game_asset(assets_dir, asset_id, quiet=False):
    """Load a game sprite extracted from the WZ data (assets/game/<id>.png, BGRA).

    The alpha channel is kept: the matcher uses it as a mask (utils._match_gray),
    so these match on the sprite alone, whatever is behind it in game.
    """
    template = cv2.imread(asset_path(assets_dir, f'game/{asset_id}.png'), cv2.IMREAD_UNCHANGED)
    if template is None and not quiet:
        print(f"[!] Warning: Failed to load game asset: {asset_id}")
    return template
