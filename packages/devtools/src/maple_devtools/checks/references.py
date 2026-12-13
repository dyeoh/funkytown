"""The package table (``docs/reference/packages.md``), generated from each ``pyproject.toml``."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from .base import REGENERATE, Generated, package_dirs

PACKAGES_DOC = "docs/reference/packages.md"
WORKSPACE_PREFIX = "maple-"
REQUIREMENT_NAME = re.compile(r"^[A-Za-z0-9_.-]+")
NONE = "—"


def _names(requirements: list[str]) -> list[str]:
    matches = (REQUIREMENT_NAME.match(requirement.strip()) for requirement in requirements)
    return sorted(match.group(0) for match in matches if match)


def _cell(names: list[str]) -> str:
    return ", ".join(f"`{name}`" for name in names) or NONE


def _row(package: Path) -> str:
    with (package / "pyproject.toml").open("rb") as handle:
        project: dict[str, Any] = tomllib.load(handle)["project"]
    requirements = _names(list(project.get("dependencies", [])))
    ours = [name for name in requirements if name.startswith(WORKSPACE_PREFIX)]
    theirs = [name for name in requirements if not name.startswith(WORKSPACE_PREFIX)]
    return f"| `{project['name']}` | {project.get('description', '')} | {_cell(ours)} | {_cell(theirs)} |"


def packages(root: Path) -> Generated:
    """The table of packages: purpose, workspace dependencies, third-party dependencies."""
    lines = [
        "# Packages",
        "",
        f"Generated from each package's `pyproject.toml` by `{REGENERATE}`. Do not edit.",
        "The allowed import directions are enforced by `.importlinter`.",
        "",
        "| Package | Purpose | Uses (workspace) | Third-party |",
        "|---|---|---|---|",
    ]
    lines.extend(_row(package) for package in package_dirs(root))
    return Generated(PACKAGES_DOC, "\n".join(lines) + "\n")
