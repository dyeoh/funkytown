"""Lint a file a coding agent has just edited, and hand the findings back to it.

Claude Code runs this after every Edit or Write (``PostToolUse`` in
``.claude/settings.json``) and passes the hook's JSON on stdin; the edited path
is ``tool_input.file_path``. A Python file under ``packages/`` is checked with
``ruff check`` and ``ruff format --check``, which read ``packages/ruff.toml``
just as CI does. Findings go to stderr with exit code 2, which Claude Code
shows to the model. Any other file exits 0 without output; exit code 1 is a
problem with the hook itself, which Claude Code shows to the user only.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import TextIO, cast

PACKAGES_DIR = "packages"
CONFIG = "ruff.toml"
PYTHON_SUFFIXES = frozenset({".py", ".pyi"})
RUFF_TIMEOUT_S = 60
OK, HOOK_ERROR, FEEDBACK = 0, 1, 2  # Claude Code: 2 sends stderr to the model


def _field(data: object, key: str) -> object:
    """``data[key]`` when ``data`` is a JSON object, else None."""
    if not isinstance(data, dict):
        return None
    return cast("dict[str, object]", data).get(key)


def edited_path(payload: str) -> Path | None:
    """The path in the hook's JSON, or None when there is none."""
    file_path = _field(_field(json.loads(payload), "tool_input"), "file_path")
    if not isinstance(file_path, str) or not file_path:
        return None
    return Path(file_path)


def repository_root(path: Path) -> Path | None:
    """The folder above ``path`` whose ``packages/ruff.toml`` governs it, or None when it is not under packages."""
    for folder in path.parents:
        if folder.name == PACKAGES_DIR and (folder / CONFIG).is_file():
            return folder.parent
    return None


def _ruff(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 (fixed arguments, no shell)
        [sys.executable, "-m", "ruff", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=RUFF_TIMEOUT_S,
        check=False,
    )


def findings(root: Path, path: Path) -> list[str]:
    """What ruff reports for ``path``: lint findings, then a note when it is not formatted."""
    where = path.relative_to(root).as_posix()
    found: list[str] = []
    lint = _ruff(root, "check", "--force-exclude", "--output-format", "concise", "--quiet", where)
    if lint.returncode != 0:
        found.extend(line for line in lint.stdout.splitlines() if line.strip())
    formatted = _ruff(root, "format", "--check", "--force-exclude", "--quiet", where)
    if formatted.returncode != 0:
        found.append(f"{where}: not formatted; run `uv run ruff format {where}`")
    return found


def run(payload: str, stderr: TextIO) -> int:
    """Lint the file named in ``payload``; returns the hook's exit code."""
    try:
        path = edited_path(payload)
    except json.JSONDecodeError as error:
        stderr.write(f"lint_edit: the hook input is not JSON ({error})\n")
        return HOOK_ERROR
    if path is None or path.suffix not in PYTHON_SUFFIXES or not path.is_file():
        return OK
    path = path.resolve()
    root = repository_root(path)
    if root is None:
        return OK
    found = findings(root, path)
    if not found:
        return OK
    stderr.write("ruff (packages/ruff.toml) reports, fix before moving on:\n" + "\n".join(found) + "\n")
    return FEEDBACK


def main(stdin: TextIO | None = None, stderr: TextIO | None = None) -> int:
    """Hook entry point: reads the JSON from stdin."""
    source = stdin if stdin is not None else sys.stdin
    return run(source.read(), stderr if stderr is not None else sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
