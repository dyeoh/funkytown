"""Commit messages follow Conventional Commits (README: commits).

The commit-msg hook runs ``python -m maple_devtools.hooks.commit_msg <message file>``.
CI runs it over a pull request's commits with ``--range <base>..HEAD``.

The first line reads ``<type>(<scope>): <subject>``, the scope being optional
as in commitizen's default pattern, and the subject is at most 50 characters,
not counting a trailing pull-request number such as `` (#57)``. Merges,
reverts and ``fixup!``/``squash!``/``amend!`` commits made by git are accepted.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

TYPES = ("feat", "fix", "docs", "refactor", "perf", "style", "test", "build", "ci", "chore", "revert", "bump")
HEADER = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[a-z0-9_./-]+)\))?!?: (?P<subject>\S.*)$")
PULL_REQUEST_SUFFIX = re.compile(r" \(#\d+\)$")
GIT_MADE = ("Merge ", "Revert ", "fixup! ", "squash! ", "amend! ")
MAX_SUBJECT = 50
GIT_TIMEOUT_S = 30
RECORD_END = "\x00"  # git writes it for %x00, after each commit's message


def first_line(message: str) -> str:
    """The first line git keeps: comment lines (``#``) and leading blank lines dropped."""
    for line in message.splitlines():
        if line.strip() and not line.startswith("#"):
            return line.rstrip()
    return ""


def problems(message: str) -> list[str]:
    """What is wrong with ``message``; empty when it follows the format."""
    header = first_line(message)
    if not header or header.startswith(GIT_MADE):
        return []  # git refuses an empty message itself
    match = HEADER.match(header)
    if match is None:
        return [f"the first line must read `<type>(<scope>): <subject>`, got `{header}`"]
    found: list[str] = []
    if match.group("type") not in TYPES:
        found.append(f"`{match.group('type')}` is not a commit type; use one of: {', '.join(TYPES)}")
    subject = PULL_REQUEST_SUFFIX.sub("", match.group("subject"))
    if len(subject) > MAX_SUBJECT:
        found.append(f"the subject is {len(subject)} characters; keep it to {MAX_SUBJECT}: `{subject}`")
    return found


def messages_in_range(revisions: str, cwd: Path) -> list[tuple[str, str]]:
    """``(commit, message)`` for every non-merge commit in ``revisions`` (``base..head``)."""
    git = shutil.which("git")
    if git is None:
        raise FileNotFoundError("git")
    result = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
        [git, "log", "--no-merges", "--format=%H%n%B%x00", revisions],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=GIT_TIMEOUT_S,
        check=True,
    )
    found: list[tuple[str, str]] = []
    for record in result.stdout.split(RECORD_END):
        commit, _, message = record.strip().partition("\n")
        if commit:
            found.append((commit, message))
    return found


def _report(where: str, found: list[str]) -> None:
    for problem in found:
        sys.stderr.write(f"{where}: {problem}\n")


def main(argv: Sequence[str] | None = None) -> int:
    """Command line entry point. Returns 1 when a message breaks the format."""
    parser = argparse.ArgumentParser(prog="python -m maple_devtools.hooks.commit_msg", description=__doc__)
    parser.add_argument("message_file", nargs="?", type=Path, help="the file git passes to the commit-msg hook")
    parser.add_argument("--range", dest="revisions", help="check every commit in a range instead, e.g. base..HEAD")
    args = parser.parse_args(argv)
    if args.revisions:
        checked = [
            (commit[:10], problems(message)) for commit, message in messages_in_range(args.revisions, Path.cwd())
        ]
    elif args.message_file:
        checked = [(str(args.message_file), problems(args.message_file.read_text(encoding="utf-8")))]
    else:
        parser.error("give a message file or --range")
    failed = False
    for where, found in checked:
        _report(where, found)
        failed = failed or bool(found)
    if failed:
        sys.stderr.write("Commit messages: see README.md, section Commits.\n")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
