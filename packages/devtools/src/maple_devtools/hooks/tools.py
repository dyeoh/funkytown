"""Running git and ruff from a hook: fixed arguments, no shell, a timeout on every call."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

TOOL_TIMEOUT_S = 60


class ToolError(Exception):
    """git is missing, or a git command failed."""


def git(root: Path, *args: str, stdin: str | None = None) -> str:
    """The output of ``git <args>`` run in ``root``; raises ``ToolError`` when it fails."""
    executable = shutil.which("git")
    if executable is None:
        raise ToolError("git is not installed")
    result = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
        [executable, *args],
        cwd=root,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TOOL_TIMEOUT_S,
        check=False,
    )
    if result.returncode != 0:
        raise ToolError(result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout


def ruff(root: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    """``ruff <args>`` run in ``root`` with this interpreter's ruff, so it finds ``packages/ruff.toml`` as CI does."""
    return subprocess.run(  # noqa: S603 (fixed arguments, no shell)
        [sys.executable, "-m", "ruff", *args],
        cwd=root,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TOOL_TIMEOUT_S,
        check=False,
    )
