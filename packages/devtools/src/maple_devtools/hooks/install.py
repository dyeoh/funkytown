"""Install the git hooks: ``uv run python -m maple_devtools.hooks.install`` (README: Hooks).

Writes a small stub for ``pre-commit``, ``commit-msg`` and ``pre-push`` into the
hooks folder that every worktree of the clone shares. At run time a stub runs
the checkout's own ``.githooks/<hook>`` when that checkout has one, so a branch
from before the hooks (``main`` until its next milestone merge, an old
``fix/*`` branch) commits as before, and removing a worktree breaks nothing.

The ``pre-push`` stub runs ``git lfs pre-push`` first, on every branch: it
takes the place of the Git LFS hook it replaces. The other Git LFS hooks
(``post-checkout``, ``post-commit``, ``post-merge``) and any other file in the
folder are left alone. A hook that is neither Git LFS's nor ours is not
replaced unless ``--force`` is given; it is then kept as ``<hook>.before-maple``.
"""

from __future__ import annotations

import argparse
import stat
import sys
from collections.abc import Sequence
from pathlib import Path

from .tools import ToolError, git

MARKER = "# Installed by maple_devtools.hooks.install"
LFS_MARKER = "This repository is configured for Git LFS"
HOOKS = ("pre-commit", "commit-msg", "pre-push")
BACKUP_SUFFIX = ".before-maple"
HEADER = f"""#!/bin/sh
{MARKER} (README.md, Hooks). Run it again rather than editing this file.
# Git runs a hook at the top of the working tree; .githooks/ is that checkout's own copy.
"""
DELEGATE = """if [ -f .githooks/{name} ]; then
    exec sh .githooks/{name} "$@"
fi
"""
PRE_PUSH = """# Git LFS first, on every branch: it uploads the large files the pushed commits need.
if ! command -v git-lfs >/dev/null 2>&1; then
    printf >&2 "\\n%s\\n\\n" "{lfs_marker} but 'git-lfs' was not found on your path."
    exit 2
fi
refs=$(cat)
printf '%s\\n' "$refs" | git lfs pre-push "$@" || exit $?
if [ -f .githooks/pre-push ]; then
    printf '%s\\n' "$refs" | sh .githooks/pre-push "$@" || exit $?
fi
"""


class HookConflictError(Exception):
    """An existing hook is neither ours nor Git LFS's; ``--force`` replaces it."""


def stub(name: str) -> str:
    """The text of the installed hook ``name``."""
    if name == "pre-push":
        return HEADER + PRE_PUSH.format(lfs_marker=LFS_MARKER)
    return HEADER + DELEGATE.format(name=name)


def hooks_dir(root: Path) -> Path:
    """The hooks folder all worktrees of the clone share."""
    if git(root, "config", "--default", "", "--get", "core.hooksPath").strip():
        raise ToolError("core.hooksPath is set; unset it (git config --unset core.hooksPath) so the shared hooks run")
    common = Path(git(root, "rev-parse", "--git-common-dir").strip())
    return (common if common.is_absolute() else root / common) / "hooks"


def foreign_hooks(folder: Path) -> list[str]:
    """The hooks among ``HOOKS`` in ``folder`` that are neither ours nor Git LFS's."""
    found: list[str] = []
    for name in HOOKS:
        target = folder / name
        text = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        if text and MARKER not in text and LFS_MARKER not in text:
            found.append(name)
    return found


def install(root: Path, *, force: bool = False) -> list[str]:
    """Write the stubs; returns what was done, one line per hook. Nothing is written when one is in the way."""
    folder = hooks_dir(root)
    foreign = foreign_hooks(folder)
    if foreign and not force:
        raise HookConflictError(
            f"{', '.join(foreign)} in {folder}: not ours or Git LFS's; look, then rerun with --force"
        )
    folder.mkdir(parents=True, exist_ok=True)
    done: list[str] = []
    for name in foreign:
        (folder / name).replace(folder / (name + BACKUP_SUFFIX))
        done.append(f"{name}: kept the old hook as {name}{BACKUP_SUFFIX}")
    for name in HOOKS:
        target = folder / name
        target.write_text(stub(name), encoding="utf-8", newline="\n")
        target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        done.append(f"{name}: installed in {folder}")
    return done


def main(argv: Sequence[str] | None = None) -> int:
    """Command line entry point. Returns 1 when nothing could be installed."""
    parser = argparse.ArgumentParser(prog="python -m maple_devtools.hooks.install", description=__doc__)
    parser.add_argument("--force", action="store_true", help="replace a hook that is not ours or Git LFS's")
    args = parser.parse_args(argv)
    try:
        done = install(Path.cwd(), force=args.force)
    except (ToolError, HookConflictError) as error:
        sys.stderr.write(f"hooks not installed: {error}\n")
        return 1
    sys.stdout.write("\n".join(done) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
