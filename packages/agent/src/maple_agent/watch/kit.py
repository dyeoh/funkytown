"""What the watchers are made of: the pictures and models of the installation, and the desktop."""

from __future__ import annotations

import sys
from collections.abc import Callable
from functools import cached_property
from pathlib import Path

from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, Clock
from maple_solver.entry_notice.text import TEXT_MODEL_ID, Weights, load_text_weights
from maple_solver.manifest import ModelError, read_manifest
from maple_vision.assets.registry import MANIFEST_NAME, AssetError, AssetFault, AssetProblem, AssetRegistry, Decode
from maple_vision.capture.client_dialog import Desktop, WindowsDesktop
from maple_vision.frames import Image

log = get_logger(__name__)

MODELS_FILE = "models.toml"


def open_desktop() -> Desktop | None:
    """The desktop with its windows; None where there is no Windows."""
    return WindowsDesktop() if sys.platform == "win32" else None


class Kit:
    """Reads what a watcher asks for, when it asks. Every picture and model is checked against its manifest.

    A picture that is missing or is not the pinned file raises ``AssetError``: that watcher is then off,
    and the others are not. A model that a watcher can look without is None, and in ``models_missing``.
    """

    def __init__(
        self, assets: Path, clock: Clock = SYSTEM_CLOCK, desktop: Callable[[], Desktop | None] = open_desktop
    ) -> None:
        self._assets = assets
        self._desktop = desktop
        self.clock = clock
        self.models_missing: tuple[str, ...] = ()  # replaced whole: any thread may read it

    @cached_property
    def _registry(self) -> AssetRegistry:
        try:
            return AssetRegistry.from_dir(self._assets)
        except ValueError as exc:  # it is there, and is no manifest
            raise AssetError([AssetProblem(MANIFEST_NAME, AssetFault.UNREADABLE, str(exc))]) from exc

    def picture(self, asset_id: str, decode: Decode = Decode.AS_STORED) -> Image:
        """One picture of the asset registry."""
        return self._registry.load(asset_id, decode=decode)

    def text_weights(self) -> Weights | None:
        """The entry notice's text check, or None when its model is missing or is not the pinned one.

        The notice is found without it, so its watcher looks all the same (the owner's decision, 2026-12-26).
        """
        try:
            return load_text_weights(read_manifest(self._assets / MODELS_FILE).entry(TEXT_MODEL_ID))
        except (ModelError, OSError) as exc:
            reason = f"{type(exc).__name__}: {exc}"
        log.error("watch.model_missing", model=TEXT_MODEL_ID, reason=reason)
        if TEXT_MODEL_ID not in self.models_missing:
            self.models_missing = (*self.models_missing, TEXT_MODEL_ID)
        return None

    def desktop(self) -> Desktop | None:
        """The desktop, or None on a system the game does not run on."""
        return self._desktop()
