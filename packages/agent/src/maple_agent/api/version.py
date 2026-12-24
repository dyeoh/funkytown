"""Which build this agent is (ADR-0011). Read once, when the agent starts."""

from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path

from maple_contracts.common import BuildStamp, VersionInfo
from maple_core.errors import SettingsError
from maple_core.logging import get_logger
from maple_core.settings import read_toml

from .. import __version__

log = get_logger(__name__)

PACKAGE = "maple-agent"
BUILD_STAMP = "build_stamp.json"  # written into the installation's folder by the deploy tool
MAX_STAMP_BYTES = 1024 * 1024  # a real one, with its file names, is a few KB
GIT_TIMEOUT_S = 10.0


def read_version(root: Path, started_at: datetime) -> VersionInfo:
    """The version of the installation in ``root``: from its build stamp, or from its checkout."""
    stamp = read_build_stamp(root)
    if stamp is not None:
        version, commit = stamp.version, stamp.commit
    else:
        version, commit = _workspace_version(root), git_revision(root)
    return VersionInfo(package=PACKAGE, version=version, git_sha=commit, started_at=started_at, build=stamp)


def read_build_stamp(root: Path) -> BuildStamp | None:
    """What the deploy tool wrote about ``root``, or None for a checkout that was not deployed."""
    try:
        with (root / BUILD_STAMP).open("rb") as file:
            data = file.read(MAX_STAMP_BYTES + 1)
        if len(data) > MAX_STAMP_BYTES:
            raise ValueError("no stamp is that large")
        return BuildStamp.model_validate_json(data.decode("utf-8-sig"))  # PowerShell writes a byte-order mark
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:  # a ``ValidationError`` is a ``ValueError``; its text quotes the file
        log.warning("api.build_stamp_unreadable", detail=type(exc).__name__)
        return None


def git_revision(root: Path) -> str | None:
    """The short commit of the checkout in ``root``; None when it is none, or git is not installed."""
    command = ("git", "rev-parse", "--short", "HEAD")
    try:
        done = subprocess.run(  # noqa: S603 (a fixed command, nothing of it comes from outside)
            command, cwd=root, capture_output=True, text=True, timeout=GIT_TIMEOUT_S, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


def _workspace_version(root: Path) -> str:
    try:
        project = read_toml(root / "pyproject.toml").get("project", {})
    except SettingsError:  # damaged: the agent starts all the same
        return __version__
    return str(project.get("version", __version__))
