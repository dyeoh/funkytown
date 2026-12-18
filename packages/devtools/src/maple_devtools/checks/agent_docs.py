"""README.md is the only rule file, for people and coding agents alike (README: coding standards).

- ``AGENTS.md`` is a symbolic link to ``README.md`` (git mode 120000), so a tool
  that reads ``AGENTS.md`` reads the README.
- ``CLAUDE.md`` holds the one line ``@README.md``: Claude Code reads ``CLAUDE.md``,
  not ``AGENTS.md``, and follows the import.
- There is no ``.cursorrules``.

Everything is read from the git index, not from the disk: a Windows clone
without symbolic links checks ``AGENTS.md`` out as a text file, and a local file
nobody committed is nobody else's business.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .base import Finding

README = "README.md"
AGENTS = "AGENTS.md"
CLAUDE = "CLAUDE.md"
CURSOR_RULES = ".cursorrules"
CLAUDE_LINES = ("@README.md",)
SYMLINK_MODE = "120000"
GIT_TIMEOUT_S = 30


class GitError(Exception):
    """git is missing, or ``root`` is not a git repository."""


def _git(root: Path, *args: str) -> str:
    git = shutil.which("git")
    if git is None:
        raise GitError("git is not installed")
    result = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
        [git, *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=GIT_TIMEOUT_S,
        check=False,
    )
    if result.returncode != 0:
        raise GitError(result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout


def index_entries(root: Path, *paths: str) -> dict[str, tuple[str, str]]:
    """Path -> (mode, blob id) for each of ``paths`` that is in the git index."""
    entries: dict[str, tuple[str, str]] = {}
    for line in _git(root, "ls-files", "--stage", "--", *paths).splitlines():
        info, _, path = line.partition("\t")
        mode, blob_id, _stage = info.split()
        entries[path] = (mode, blob_id)
    return entries


def blob(root: Path, blob_id: str) -> str:
    """The content of a blob: a link's target, or a file's text."""
    return _git(root, "cat-file", "blob", blob_id)


def _agents_problem(root: Path, entry: tuple[str, str] | None) -> str | None:
    if entry is None:
        return f"{AGENTS} is not in git: add it as a link with `ln -s {README} {AGENTS}`"
    mode, blob_id = entry
    if mode != SYMLINK_MODE:
        return f"{AGENTS} must be a symbolic link to {README}, not a file (git mode {mode})"
    target = blob(root, blob_id).strip()
    if target != README:
        return f"{AGENTS} links to `{target}`; it must link to {README}"
    return None


def _claude_problem(root: Path, entry: tuple[str, str] | None) -> str | None:
    if entry is None:
        return f"{CLAUDE} is not in git: it holds the one line `{CLAUDE_LINES[0]}`"
    if tuple(blob(root, entry[1]).splitlines()) != CLAUDE_LINES:
        return f"{CLAUDE} must hold only the line `{CLAUDE_LINES[0]}`: rules go in {README}"
    return None


def check(root: Path) -> list[Finding]:
    """AGENTS.md not a link to README.md, CLAUDE.md more than its import, or a .cursorrules file."""
    try:
        entries = index_entries(root, AGENTS, CLAUDE, CURSOR_RULES)
        problems = [
            (AGENTS, _agents_problem(root, entries.get(AGENTS))),
            (CLAUDE, _claude_problem(root, entries.get(CLAUDE))),
        ]
    except GitError as error:
        return [Finding(AGENTS, 1, f"cannot read the git index ({error})")]
    if CURSOR_RULES in entries:
        problems.append((CURSOR_RULES, f"delete {CURSOR_RULES}: rules go in {README}"))
    return [Finding(path, 1, problem) for path, problem in problems if problem]
