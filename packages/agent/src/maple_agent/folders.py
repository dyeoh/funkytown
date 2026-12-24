"""Where the agent keeps its own things, and where the program it is part of is installed.

The data folder holds the settings file, the secrets, the logs and what the local API serves as
debug files. It is one folder for each Windows user, private to them, which the lock files of the
secret stores rely on (ADR-0006). It is never the legacy bot's folder.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from maple_core.errors import SettingsError
from maple_core.settings import env_text

DATA_DIR_VARIABLE = "MAPLE_DATA_DIR"
DATA_DIR_OPTION = "--data-dir"
LOCAL_APP_DATA = "LOCALAPPDATA"
FOLDER_NAME = "maple-agent"
ASSETS = "assets"
ASSET_MANIFEST = "manifest.json"


@dataclass(frozen=True, slots=True)
class DataFolder:
    """The agent's data folder. Its secrets are placed by ``maple_core.secrets.default_resolver``."""

    root: Path
    named_by: str = "the default"  # or the option or variable that named it

    @property
    def settings_file(self) -> Path:
        """The settings, which a person edits. There need not be one."""
        return self.root / "settings.toml"

    @property
    def log_file(self) -> Path:
        """The JSON log. It names the API token's fingerprint, so it lies outside ``debug`` (ADR-0007)."""
        return self.root / "logs" / "agent.log"

    @property
    def debug(self) -> Path:
        """What the local API serves: ``debug/<folder>/<file>``. Nothing private belongs here."""
        return self.root / "debug"

    def make(self) -> None:
        """Make the folders that are missing. Raises ``OSError``."""
        for folder in (self.root, self.log_file.parent, self.debug):
            folder.mkdir(parents=True, exist_ok=True)


def data_folder(given: Path | None = None, environ: Mapping[str, str] | None = None) -> DataFolder:
    """The folder ``given`` on the command line, else the environment's, else the Windows user's own.

    Nothing is made or read. A ``SettingsError`` when nothing names one, as on a system without ``LOCALAPPDATA``.
    """
    if given is not None:
        if not str(given).strip():
            raise SettingsError(f"{DATA_DIR_OPTION} names no folder")
        return DataFolder(given.absolute(), DATA_DIR_OPTION)
    named = env_text(DATA_DIR_VARIABLE, environ)
    if named is not None:
        return DataFolder(Path(named).absolute(), DATA_DIR_VARIABLE)
    local = env_text(LOCAL_APP_DATA, environ)
    if local is None:
        raise SettingsError(f"no data folder: give {DATA_DIR_OPTION} or set {DATA_DIR_VARIABLE}")
    return DataFolder(Path(local).absolute() / FOLDER_NAME)


def installation(start: Path | None = None) -> Path:
    """The nearest folder at or above this file (or ``start``) that holds the assets.

    It is the checkout, or the bundle when its Python environment lies inside it (ADR-0011).
    """
    here = (start or Path(__file__)).resolve()
    for folder in (here, *here.parents):
        if (folder / ASSETS / ASSET_MANIFEST).is_file():
            return folder
    raise SettingsError(f"no {ASSETS}/{ASSET_MANIFEST} at or above {here}: the installation is incomplete")
