"""
Consumable Manager
==================

Centralized manager for the two consumables every class uses: the wealth
potion and the union meso coupon. Nothing else is pressed: the EXP buff,
the mush buff, double EXP and union luck were dropped on the owner's word
(2026-12-25), and a command book that still names keys for them is not
asked for them.

The two keys are common to all classes and come from the settings
(``consumables.wealth_key``, ``consumables.union_meso_key``; default ``y``
and ``7``). A command book whose character has them on other keys says so
in its Key class (``WEALTH`` or ``WEALTH_POTION``, ``UNION_MESO``), and
that wins. An empty setting turns a consumable off for every class that
does not name its own key.

Integration point: called from bot.py main loop while mobbing keys
are already released, right after command_book.buff.main().

Meso cap awareness: when the daily meso acquisition cap is reached
(detected by notifier via MAX_MESO template), the manager suppresses
wealth and union meso presses to avoid wasting potions. The cap flag
resets on character swap (configure()) or midnight (reset_cap()).
"""

import time

from src.common import config, utils
from src.common.command_timing import t
from src.common.local_settings import local_settings
from src.common.vkeys import press

# ---------------------------------------------------------------------------
# Cooldowns (seconds)
# ---------------------------------------------------------------------------
WEALTH_COOLDOWN = 30.5 * 60       # 30.5 minutes (small wealth potion)
UNION_MESO_COOLDOWN = 30.5 * 60   # 30.5 minutes

# ---------------------------------------------------------------------------
# The common keys: one setting each, with the key most characters have them on.
# Not in local_settings' DEFAULT_CONFIG on purpose: defaults there are written
# into every config file, where they would outlive a new default.
# ---------------------------------------------------------------------------
_COMMON_KEY_SETTINGS = {
    'wealth':     ('consumables.wealth_key', 'y'),
    'union_meso': ('consumables.union_meso_key', '7'),
}

# ---------------------------------------------------------------------------
# A command book's own keys: Key attribute names that override the common key.
# ---------------------------------------------------------------------------
_POTION_KEY_NAMES = {
    'wealth':     ['WEALTH', 'WEALTH_POTION'],
    'union_meso': ['UNION_MESO'],
}

# Buff icon template map: consumable name -> templates.py constant name.
# Used by _buff_active() to check the buff bar for active icons.
_BUFF_TEMPLATE_NAMES = {
    'wealth': 'WEALTH_BUFF',
    'union_meso': 'UNION_MESO_BUFF',
}


class ConsumableManager:
    """
    Centralized consumable potion and buff manager.

    Takes the two keys from the settings, or from the current command
    book's Key class when it names its own. Manages two independent
    cooldown timers:
      - **wealth**: presses the wealth potion key
      - **union_meso**: presses the union meso key

    Buff icon verification: when templates are available, checks the buff
    bar (top 1/8th of frame) for active buff icons before pressing. If the
    icon is visible, the press is skipped. When templates are not captured
    yet, falls back to timer-only behavior.

    Usage::

        # At startup (in main.py or bot.py)
        config.consumables = ConsumableManager()

        # When command book loads
        config.consumables.configure(command_book.module)

        # Each main-loop iteration (mobbing keys already released, after the buffs)
        config.consumables.check_and_apply()
    """

    def __init__(self):
        self._keys = {}       # consumable_name -> key string
        self._timers = {}     # consumable_name -> last_press_time (0 = never)
        self._cooldowns = {
            'wealth': WEALTH_COOLDOWN,
            'union_meso': UNION_MESO_COOLDOWN,
        }
        self.meso_capped = False  # Set by notifier when daily cap reached

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def configure(self, module):
        """
        Set the two keys for a command book: its own where its Key class
        names one, the common key from the settings otherwise.

        Resets all timers so consumables fire on the first buff cycle
        after loading a new command book. Also clears the meso cap flag
        since this is called on character swap.

        Args:
            module: The imported command book module (may have a Key class).
        """
        self._keys.clear()
        self._timers.clear()
        self.meso_capped = False

        key_class = getattr(module, 'Key', None)
        found = []
        for consumable in _COMMON_KEY_SETTINGS:
            key, source = self._key_for(consumable, key_class)
            if not key:
                continue
            self._keys[consumable] = key
            found.append(f'{consumable} ({key}, {source})')

        if found:
            print(f"[Consumables] Keys loaded: {', '.join(found)}")

    @staticmethod
    def _key_for(consumable, key_class):
        """(key, where it came from) for CONSUMABLE; the key is empty when it is off."""
        for attr in _POTION_KEY_NAMES[consumable]:
            own = getattr(key_class, attr, None)
            if own:
                return own, 'command book'
        setting, default = _COMMON_KEY_SETTINGS[consumable]
        return local_settings.get(setting, default) or '', 'common'

    def reset_cap(self):
        """Reset the daily meso cap flag (called at midnight or on demand)."""
        if self.meso_capped:
            print('[Consumables] Daily meso cap flag cleared')
        self.meso_capped = False

    # ------------------------------------------------------------------
    # Main loop entry point
    # ------------------------------------------------------------------

    def check_and_apply(self):
        """
        Check all consumable timers and press keys as needed.

        Called from bot.py main loop while mobbing keys are released.
        Skips wealth and union meso presses if the daily meso cap has
        been reached. For each consumable, also checks the buff bar for
        an active icon — if the buff is still visible, skips the press
        and resets the timer to avoid hammering.

        Returns True if any consumable was pressed.
        """
        if not self._keys:
            return False

        frame = config.capture.frame
        now = time.time()
        pressed_any = False

        # --- Wealth potion (independent timer) ---
        if not self.meso_capped and self._should_apply('wealth', now):
            if self._buff_active('wealth', frame):
                self._timers['wealth'] = now
            else:
                self._press_key('wealth')
                self._timers['wealth'] = time.time()
                pressed_any = True

        # --- Union meso coupon (independent timer) ---
        if not self.meso_capped and self._should_apply('union_meso', now):
            if self._buff_active('union_meso', frame):
                self._timers['union_meso'] = now
            else:
                self._press_key('union_meso')
                self._timers['union_meso'] = time.time()
                pressed_any = True

        return pressed_any

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _should_apply(self, name, now):
        """Check if a consumable's cooldown has elapsed."""
        if name not in self._keys:
            return False
        last = self._timers.get(name, 0)
        cooldown = self._cooldowns.get(name, WEALTH_COOLDOWN)
        return last == 0 or now - last > cooldown

    def _buff_active(self, name, frame):
        """
        Check if a buff's icon is visible in the buff bar.

        Uses the top 1/8th of the frame (standard buff bar ROI).
        Returns True if the icon is found, False if not found or
        if no template exists for this consumable.

        When the template is None (not yet captured from the live game),
        returns False — the system falls back to timer-only behavior.
        """
        import src.common.templates as templates

        attr_name = _BUFF_TEMPLATE_NAMES.get(name)
        if attr_name is None:
            return False

        template = getattr(templates, attr_name, None)
        if template is None:
            return False

        if frame is None:
            return False

        buff_strip = frame[:frame.shape[0] // 8, :]
        threshold = getattr(templates.thresholds, attr_name, 0.80)
        matches = utils.multi_match(buff_strip, template, threshold=threshold)
        return len(matches) > 0

    def _press_key(self, name):
        """Press a consumable key with anti-detection timing."""
        key = self._keys.get(name)
        if not key:
            return
        press(key, 1, down_time=t.buff_delay())
        time.sleep(utils.rand_float(0.5, 0.8))
