"""What the watchers are made of: the pictures and models of the installation, and the desktop."""

from __future__ import annotations

import sys
from collections.abc import Callable
from functools import cached_property
from pathlib import Path

from maple_core.timing import SYSTEM_CLOCK, Clock
from maple_solver.entry_notice.text import TEXT_MODEL_ID, Weights, load_text_weights
from maple_solver.manifest import read_manifest
from maple_vision.assets.registry import MANIFEST_NAME, AssetError, AssetFault, AssetProblem, AssetRegistry, Decode
from maple_vision.capture.client_dialog import Desktop, WindowsDesktop
from maple_vision.frames import Image

MODELS_FILE = "models.toml"


def open_desktop() -> Desktop | None:
    """The desktop with its windows; None where there is no Windows."""
    return WindowsDesktop() if sys.platform == "win32" else None


class Kit:
    """Reads what a watcher asks for, when it asks. Every picture and model is checked against its manifest.

    What is missing or is not the pinned file raises ``AssetError`` or ``ModelError``: that watcher
    is then off, and the others are not.
    """

    def __init__(
        self, assets: Path, clock: Clock = SYSTEM_CLOCK, desktop: Callable[[], Desktop | None] = open_desktop
    ) -> None:
        self._assets = assets
        self._desktop = desktop
        self.clock = clock

    @cached_property
    def _registry(self) -> AssetRegistry:
        try:
            return AssetRegistry.from_dir(self._assets)
        except ValueError as exc:  # it is there, and is no manifest
            raise AssetError([AssetProblem(MANIFEST_NAME, AssetFault.UNREADABLE, str(exc))]) from exc

    def picture(self, asset_id: str, decode: Decode = Decode.AS_STORED) -> Image:
        """One picture of the asset registry."""
        return self._registry.load(asset_id, decode=decode)

    def text_weights(self) -> Weights:
        """The entry notice's text check."""
        return load_text_weights(read_manifest(self._assets / MODELS_FILE).entry(TEXT_MODEL_ID))

    def desktop(self) -> Desktop | None:
        """The desktop, or None on a system the game does not run on."""
        return self._desktop()
