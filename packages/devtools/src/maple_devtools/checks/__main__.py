"""Run every repository check: ``python -m maple_devtools.checks [--write] [--root PATH]``.

``--write`` regenerates the generated files first. The exit code is 1 when
anything is wrong, so CI fails on a stale reference or a broken rule.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from . import adr_refs, agent_docs, budgets, log_events, module_state, private_names, readmes, references
from .base import Finding, Generated, stale, write

CHECKS: tuple[Callable[[Path], list[Finding]], ...] = (
    adr_refs.check,
    agent_docs.check,
    log_events.check,
    module_state.check,
    private_names.check,
    readmes.check,
    budgets.check,
)


def generated(root: Path) -> list[Generated]:
    """Every generated file, as the code gives it now."""
    return [log_events.catalogue(root), references.packages(root), budgets.table(root), *readmes.documents(root)]


def run(root: Path, *, regenerate: bool) -> list[Finding]:
    """Every finding for the repository at ``root``; with ``regenerate`` the generated files are written first."""
    if regenerate:
        for document in generated(root):
            write(root, document)
    findings = [finding for check in CHECKS for finding in check(root)]
    for document in generated(root):
        findings.extend(stale(root, document))
    return findings


def main(argv: Sequence[str] | None = None) -> int:
    """Command line entry point. Returns the process exit code."""
    parser = argparse.ArgumentParser(prog="python -m maple_devtools.checks", description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate the generated files before checking")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root (default: current folder)")
    args = parser.parse_args(argv)
    findings = run(args.root.resolve(), regenerate=args.write)
    for finding in findings:
        sys.stdout.write(finding.render() + "\n")
    sys.stdout.write(f"{len(findings)} finding(s)\n" if findings else "all checks passed\n")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
