"""Single source of truth for "are we running in a VM" detection.

Used by both src/common/timing.py (performance-profile selection) and
src/common/vkeys.py (mouse-input backend selection) — previously each did
its own separate WMI subprocess check at import time; consolidated here so
there's exactly one query instead of two.

Two answers, kept apart on purpose:

* ``is_vm_environment()`` — the timing switch (the 3.5x VM profile). Still the
  original ``wmic`` check. ``wmic`` is missing on recent Windows 11 builds,
  where it says "not a VM" even inside Hyper-V; the bots have farmed at
  bare-metal timing that way, so it is left as is.
* ``detected_vm()`` — what the machine really is, from the BIOS strings in the
  registry (no subprocess). Picks the mouse path in vkeys (Interception does
  not move the Hyper-V cursor), gates the mouse self-test, logged at start-up.
"""

import subprocess
import winreg

_VM_MANUFACTURER_MARKERS = ('virtual', 'hyper-v', 'vmware', 'virtualbox')
_BIOS_KEY = r'HARDWARE\DESCRIPTION\System\BIOS'
_BIOS_VALUES = ('SystemManufacturer', 'SystemProductName')


def _wmic_model():
    """``wmic computersystem get model`` output, or None when wmic is unavailable."""
    try:
        return subprocess.check_output(
            'wmic computersystem get model', shell=True, text=True, stderr=subprocess.DEVNULL
        )
    except Exception:
        return None


def _bios_strings():
    """'Manufacturer / Product' from the registry, or None."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _BIOS_KEY) as key:
            parts = [str(winreg.QueryValueEx(key, name)[0]).strip() for name in _BIOS_VALUES]
    except OSError:
        return None
    return ' / '.join(parts)


def _looks_virtual(text):
    if not text:
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in _VM_MANUFACTURER_MARKERS)


# Computed once at import — a VM's manufacturer/model string doesn't change
# mid-session, so there's no need to re-run the checks per call.
_WMIC = _wmic_model()
_BIOS = _bios_strings()
_IS_VM = _looks_virtual(_WMIC)
_DETECTED_VM = _looks_virtual(_BIOS)


def is_vm_environment() -> bool:
    """The timing switch: True when the (legacy) wmic check says this is a VM."""
    return _IS_VM


def detected_vm() -> bool:
    """True when the BIOS strings say this machine is a VM, whatever wmic says."""
    return _DETECTED_VM


def describe() -> str:
    """One log line: what the machine is, and which behaviour the bot chose."""
    wmic = 'unavailable' if _WMIC is None else ' '.join(_WMIC.split()[1:]) or 'empty'
    mouse = 'SetCursorPos/mouse_event' if _DETECTED_VM else 'Interception'
    timing = 'VM' if _IS_VM else 'bare-metal'
    return (f"[VM] BIOS: {_BIOS or 'unreadable'} -> {'VM' if _DETECTED_VM else 'not a VM'} "
            f"(mouse: {mouse}); wmic: {wmic} -> {timing} timing")
