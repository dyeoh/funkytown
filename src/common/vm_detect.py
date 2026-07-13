"""Single source of truth for "are we running in a VM" detection.

Used by both src/common/timing.py (performance-profile selection) and
src/common/vkeys.py (mouse-input backend selection) — previously each did
its own separate WMI subprocess check at import time; consolidated here so
there's exactly one query instead of two.
"""

import subprocess

_VM_MANUFACTURER_MARKERS = ('virtual', 'hyper-v', 'vmware', 'virtualbox')


def _detect_vm() -> bool:
    try:
        output = subprocess.check_output(
            'wmic computersystem get model', shell=True, text=True, stderr=subprocess.DEVNULL
        )
    except Exception:
        return False
    output_lower = output.lower()
    return any(marker in output_lower for marker in _VM_MANUFACTURER_MARKERS)


# Computed once at import — a VM's manufacturer/model string doesn't change
# mid-session, so there's no need to re-run the subprocess check per call.
_IS_VM = _detect_vm()


def is_vm_environment() -> bool:
    """Return True if this process appears to be running inside a VM."""
    return _IS_VM
