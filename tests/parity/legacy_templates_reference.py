"""Frozen copy of the legacy screenshot-template loader, for the template parity tests.

Verbatim from ``src/common/templates.py`` at ``legacy-baseline`` (``asset_path``,
``load_template`` and ``reload_template``), with the assets folder passed in so a test can
point both sides at the same folder. Do not change it: it is what the adapter must equal.
"""

import os

import cv2


def asset_path(assets_dir, filename):
    """Get full path to an asset file."""
    return os.path.join(assets_dir, filename)


def load_template(assets_dir, filename, grayscale=True, quiet=False, base_dir=None):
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
    path = os.path.join(base_dir, filename) if base_dir else asset_path(assets_dir, filename)
    flag = 0 if grayscale else cv2.IMREAD_COLOR
    template = cv2.imread(path, flag)
    if template is None and not quiet:
        print(f"[!] Warning: Failed to load template: {filename}")
    return template


def reload_template(assets_dir, filename, grayscale=True):
    """Reload a template from disk without restarting the bot.

    Useful for iterating on templates during development.
    Updates the module-level variable if it matches a known template name.

    Returns:
        The reloaded template array, or None if file not found
    """
    template = load_template(assets_dir, filename, grayscale=grayscale)
    if template is not None:
        print(f"[Templates] Reloaded: {filename}")
    return template
