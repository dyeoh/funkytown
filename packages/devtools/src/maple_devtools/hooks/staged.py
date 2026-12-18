"""Lint the staged Python files under ``packages/``: the git pre-commit hook (README: Hooks).

Runs ``ruff check`` and ``ruff format --check`` on what is staged, not on the
working copy: a file that also has unstaged changes is checked from the index
through stdin. Ruff reads ``packages/ruff.toml`` as it does in CI. Legacy
``src/`` and ``main.py`` are not checked, as in CI. Exit code 1 blocks the commit.
"""

from __future__ import annotations

import sys
from pathlib import Path

from .tools import ToolError, git, ruff

PACKAGES_DIR = "packages"
PYTHON_SUFFIXES = (".py", ".pyi")
REFORMAT_PREFIX = "Would reformat"


def staged_python_files(root: Path) -> list[str]:
    """Python files under ``packages/`` that the next commit adds or changes."""
    listed = git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z", "--", PACKAGES_DIR)
    return [name for name in listed.split("\0") if name.endswith(PYTHON_SUFFIXES)]


def with_unstaged_changes(root: Path, files: list[str]) -> set[str]:
    """Those of ``files`` whose working copy differs from the staged copy."""
    if not files:
        return set()
    return {name for name in git(root, "diff", "--name-only", "-z", "--", *files).split("\0") if name}


def _lint_output(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip()]


def _unformatted(root: Path, files: list[str]) -> list[str]:
    # By exit code, not by ruff's wording: the text of `format --check` changes between ruff versions.
    if ruff(root, "format", "--check", "--force-exclude", *files).returncode == 0:
        return []
    return [name for name in files if ruff(root, "format", "--check", "--force-exclude", name).returncode != 0]


def check_working_copies(root: Path, files: list[str]) -> list[str]:
    """Ruff's findings for ``files`` as they are on disk (their staged copy is the same)."""
    if not files:
        return []
    found = _lint_output(ruff(root, "check", "--force-exclude", "--output-format", "concise", "--quiet", *files).stdout)
    found.extend(f"{REFORMAT_PREFIX}: {name}" for name in _unformatted(root, files))
    return found


def check_staged_copy(root: Path, name: str) -> list[str]:
    """Ruff's findings for the staged copy of ``name``, read from the index."""
    staged = git(root, "show", f":{name}")
    lint = ruff(
        root,
        "check",
        "--force-exclude",
        "--output-format",
        "concise",
        "--quiet",
        "--stdin-filename",
        name,
        "-",
        stdin=staged,
    )
    found = _lint_output(lint.stdout)
    formatted = ruff(root, "format", "--check", "--force-exclude", "--stdin-filename", name, "-", stdin=staged)
    if formatted.returncode != 0:
        found.append(f"{REFORMAT_PREFIX}: {name} (staged copy)")
    return found


def problems(root: Path) -> list[str]:
    """Every ruff finding for the staged Python files under ``packages/``."""
    files = staged_python_files(root)
    partly = with_unstaged_changes(root, files)
    found = check_working_copies(root, [name for name in files if name not in partly])
    for name in sorted(partly):
        found.extend(check_staged_copy(root, name))
    return found


def main(root: Path | None = None) -> int:
    """Hook entry point; git runs hooks at the top of the working tree. Returns 1 to block the commit."""
    try:
        found = problems(root if root is not None else Path.cwd())
    except ToolError as error:
        sys.stderr.write(f"pre-commit: {error}\n")
        return 1
    if not found:
        return 0
    sys.stderr.write("ruff (packages/ruff.toml) on the staged files:\n" + "\n".join(found) + "\n")
    sys.stderr.write("Fix them, or run `uv run ruff format <file>` for formatting, then stage again.\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
