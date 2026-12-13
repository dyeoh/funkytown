"""Shared pieces of the repository checks: findings, source walking, generated files."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

PACKAGES_DIR = "packages"
REGENERATE = "python -m maple_devtools.checks --write"


@dataclass(frozen=True, slots=True)
class Finding:
    """One violation: where it is and what is wrong."""

    path: str
    line: int
    message: str

    def render(self) -> str:
        """``path:line: message``, the form editors and CI logs link."""
        return f"{self.path}:{self.line}: {self.message}"


@dataclass(frozen=True, slots=True)
class Generated:
    """A generated file: where it lives and what it must contain."""

    path: str
    content: str


def relative(root: Path, path: Path) -> str:
    """``path`` below ``root``, with forward slashes."""
    return path.relative_to(root).as_posix()


def package_dirs(root: Path) -> list[Path]:
    """Every package directory (one that has a ``src`` folder), by name."""
    return sorted(p.parent for p in (root / PACKAGES_DIR).glob("*/src"))


def package_sources(root: Path) -> Iterator[Path]:
    """Every Python source file of every package (tests and benchmarks excluded)."""
    for package in package_dirs(root):
        yield from sorted(p for p in (package / "src").rglob("*.py") if "__pycache__" not in p.parts)


def parse(path: Path) -> ast.Module:
    """The syntax tree of ``path``."""
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def stale(root: Path, document: Generated) -> list[Finding]:
    """A finding when the committed copy of ``document`` differs from what the code gives now."""
    target = root / document.path
    if target.is_file() and target.read_text(encoding="utf-8") == document.content:
        return []
    return [Finding(document.path, 1, f"generated content is stale: run `{REGENERATE}`")]


def write(root: Path, document: Generated) -> None:
    """Write ``document`` (LF line endings, parents created)."""
    target = root / document.path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(document.content, encoding="utf-8", newline="\n")
