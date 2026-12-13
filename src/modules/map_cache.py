"""Minimap border cache persistence, keyed by the current routine's map name."""

import json
import os
from os.path import basename, splitext

import cv2

from src.common import config

# Bumped whenever the minimap-corner detection algorithm changes in a way
# that makes previously-cached mm_tl/mm_br values untrustworthy (e.g. the
# switch from fixed-pixel corner templates to structural border detection —
# old cache entries recorded whatever the buggy old detector found, which
# would otherwise be silently treated as "valid" and skip fresh detection).
DETECTOR_VERSION = 5  # 5: docked at the left edge, two agreeing measurements (Maple cached scenery)


class MapCache:
    """Loads/saves cached minimap corner coordinates, one file per map."""

    @staticmethod
    def get_map_name(routine_path=None):
        """Get map name from routine path by stripping 'loot' and 'vac' suffixes.

        Examples:
            'royallib2loot.csv' -> 'royallib2'
            'royallib2vac.csv'  -> 'royallib2'
            'wavesofthevoid1.csv' -> 'wavesofthevoid1'
        """
        if routine_path is None:
            if config.routine and config.routine.path:
                routine_path = config.routine.path
            else:
                return None
        name = splitext(basename(routine_path))[0]
        while name.endswith('loot') or name.endswith('vac'):
            if name.endswith('loot'):
                name = name[:-4]
            elif name.endswith('vac'):
                name = name[:-3]
        return name if name else None

    def load(self, window: dict, routine_path=None):
        """Load cached minimap borders for the current map.

        Args:
            window: The Capture window dict (needs 'width'/'height' to
                    invalidate the cache if the window size changed).
            routine_path: The routine whose map it is, when that is not the
                    loaded one (it is about to be loaded).

        Returns:
            Tuple of (mm_tl, mm_br) if cache exists and is valid, None otherwise.
        """
        map_name = self.get_map_name(routine_path)
        if not map_name:
            return None

        cache_path = os.path.join('resources', 'maps', f'{map_name}.json')
        if not os.path.exists(cache_path):
            return None

        try:
            with open(cache_path) as f:
                data = json.load(f)

            if data.get('detector_version') != DETECTOR_VERSION:
                print("[Capture] Map cache from an older detector version, recalibrating")
                return None

            mm_tl = tuple(data['mm_tl'])
            mm_br = tuple(data['mm_br'])

            # Invalidate if window dimensions changed
            cached_w = data.get('window_width')
            cached_h = data.get('window_height')
            if cached_w and cached_h and (
                cached_w != window['width'] or cached_h != window['height']
            ):
                print("[Capture] Map cache window size mismatch, recalibrating")
                return None

            if mm_tl[0] >= mm_br[0] or mm_tl[1] >= mm_br[1]:
                return None

            print(f"[Capture] Loaded cached minimap borders for '{map_name}'")
            return mm_tl, mm_br
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return None

    def save(self, mm_tl, mm_br, window: dict, minimap_img=None, routine_path=None):
        """Save minimap borders and screenshot to cache for the current map (see load for ROUTINE_PATH)."""
        map_name = self.get_map_name(routine_path)
        if not map_name:
            return

        maps_dir = os.path.join('resources', 'maps')
        os.makedirs(maps_dir, exist_ok=True)

        cache_path = os.path.join(maps_dir, f'{map_name}.json')
        data = {
            'detector_version': DETECTOR_VERSION,
            'mm_tl': list(mm_tl),
            'mm_br': list(mm_br),
            'window_width': window['width'],
            'window_height': window['height']
        }

        with open(cache_path, 'w') as f:
            json.dump(data, f, indent=2)

        if minimap_img is not None:
            screenshot_path = os.path.join(maps_dir, f'{map_name}_minimap.png')
            cv2.imwrite(screenshot_path, minimap_img)

        print(f"[Capture] Saved minimap borders for '{map_name}'")
