"""Every ``ADR-NNNN`` reference resolves to a file, and the ADR index lists every ADR.

The documents once cited four ADRs that were never written; this is the check
that would have caught it. The legacy bot (``src/``) and data folders are not scanned.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path

from .base import Finding, relative

ADR_DIR = "docs/adr"
INDEX = "docs/adr/README.md"
REFERENCE = re.compile(r"\bADR-(\d+)")
ADR_FILE = re.compile(r"^(\d{4})-.+\.md$")
TEMPLATE_NUMBER = "0000"
DIGITS = 4
TEXT_SUFFIXES = frozenset({".md", ".py", ".toml", ".json", ".yml", ".yaml", ".cfg", ".ps1"})
TEXT_NAMES = frozenset({".importlinter"})
SKIP_DIRS = frozenset({".git", ".venv", "__pycache__", "node_modules", ".pytest_cache", ".ruff_cache"})
# The legacy bot and its data, and build output (dist holds copies of legacy files: the live-check bundle).
SKIP_TOP_DIRS = frozenset({"src", "assets", "resources", "logs", ".settings", "dist", "build"})
SKIP_FILES = frozenset({"CHANGELOG.md", "uv.lock"})


def adr_files(root: Path) -> dict[str, str]:
    """ADR number -> file name, for every ADR except the template."""
    found: dict[str, str] = {}
    for path in sorted((root / ADR_DIR).glob("*.md")):
        match = ADR_FILE.match(path.name)
        if match and match.group(1) != TEMPLATE_NUMBER:
            found[match.group(1)] = path.name
    return found


def text_files(root: Path) -> Iterator[Path]:
    """Every text file that may cite an ADR."""
    for folder, dirs, files in os.walk(root):
        at_top = Path(folder) == root
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (at_top and d in SKIP_TOP_DIRS))
        for name in sorted(files):
            path = Path(folder) / name
            if name not in SKIP_FILES and (path.suffix in TEXT_SUFFIXES or name in TEXT_NAMES):
                yield path


def _line_findings(where: str, number: int, line: str, known: dict[str, str]) -> list[Finding]:
    findings: list[Finding] = []
    for match in REFERENCE.finditer(line):
        digits = match.group(1)
        if len(digits) != DIGITS:
            findings.append(Finding(where, number, f"write {match.group(0)} with four digits (ADR-{int(digits):04d})"))
        elif digits not in known:
            findings.append(Finding(where, number, f"{match.group(0)} does not exist in {ADR_DIR}"))
    return findings


def check(root: Path) -> list[Finding]:
    """Dangling or malformed ADR references, and ADRs missing from the index."""
    known = adr_files(root)
    findings: list[Finding] = []
    for path in text_files(root):
        where = relative(root, path)
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for number, line in enumerate(lines, start=1):
            findings.extend(_line_findings(where, number, line, known))
    index = root / INDEX
    listed = index.read_text(encoding="utf-8") if index.is_file() else ""
    findings.extend(
        Finding(INDEX, 1, f"{name} is not listed in the ADR index") for name in known.values() if name not in listed
    )
    return findings
