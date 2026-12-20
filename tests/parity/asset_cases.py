"""What the asset parity tests and the live check share.

No pytest and no asset tools here: ``tests/live/assets`` runs on a VM, which has the bot's
packages only (``maple_assettools`` is an offline tool and is not on a VM).
"""

from __future__ import annotations

import numpy as np

# Manifest entries whose file is not in the repository: none since the stale
# ui.dialog.lie_detector_passed_ok gave way to the OK button sprites (2026-12-20).
KNOWN_MISSING: tuple[str, ...] = ()


def assert_same_image(new, old) -> None:
    """Both None, or two arrays a caller cannot tell apart."""
    if old is None:
        assert new is None
        return
    assert type(new) is type(old) is np.ndarray
    assert new.dtype == old.dtype
    assert new.shape == old.shape
    assert new.strides == old.strides
    assert new.flags.c_contiguous == old.flags.c_contiguous
    assert new.flags.writeable == old.flags.writeable
    assert new.flags.owndata == old.flags.owndata
    assert new.tobytes() == old.tobytes()
