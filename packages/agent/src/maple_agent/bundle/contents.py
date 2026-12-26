"""Which assets a watch-only agent reads: found by loading its watchers, so the list cannot go stale."""

from __future__ import annotations

import shutil
from pathlib import Path

from maple_solver.entry_notice.text import TEXT_MODEL_ID, Weights
from maple_solver.manifest import read_manifest
from maple_vision.assets.registry import MANIFEST_NAME, AssetError, AssetRegistry, Decode
from maple_vision.frames import Image

from ..bootstrap import PLAYER_MARKER
from ..watch import Kit, watcher_plans
from ..watch.kit import MODELS_FILE
from .manifest import BundleError


class NotingKit(Kit):
    """A kit that notes the files it is asked for."""

    def __init__(self, assets: Path) -> None:
        super().__init__(assets, desktop=lambda: None)
        self._root = assets
        self._entries = AssetRegistry.from_dir(assets)
        self.files: list[str] = []

    def picture(self, asset_id: str, decode: Decode = Decode.AS_STORED) -> Image:
        """See ``Kit``."""
        self.files.append(self._entries.entry(asset_id).file)
        return super().picture(asset_id, decode)

    def text_weights(self) -> Weights | None:
        """See ``Kit``."""
        file = read_manifest(self._root / MODELS_FILE).entry(TEXT_MODEL_ID).file
        self.files.append(file.relative_to(self._root).as_posix())
        return super().text_weights()


def needed_assets(assets: Path) -> tuple[str, ...]:
    """Every file under ``assets`` that the capture and the watchers read, the two manifests first.

    Each is loaded, so it is there and is the pinned one: else a ``BundleError``. That makes this the
    check of a finished bundle's assets too.
    """
    try:
        kit = NotingKit(assets)
        kit.picture(PLAYER_MARKER)
        for plan in watcher_plans():
            plan.load(kit)
    except (AssetError, OSError, ValueError) as exc:
        raise BundleError(f"the assets are not complete: {exc}") from None
    if kit.models_missing:
        raise BundleError(f"models are missing or wrong: {', '.join(kit.models_missing)}")
    return (MANIFEST_NAME, MODELS_FILE, *sorted(set(kit.files)))


def copy_assets(source: Path, target: Path) -> tuple[str, ...]:
    """Copy what is needed from one assets folder to another. The manifests are copied whole and unchanged."""
    names = needed_assets(source)
    for name in names:
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, target / name)
    return names
