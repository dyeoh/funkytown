"""Performance budgets (``docs/standards/performance.toml``) and the benchmarks that hold them.

A budget marked ``enforced`` must be measured by a benchmark, and a benchmark
may only cite a budget that exists and is enforced. ``planned`` budgets belong
to a phase that has not been ported yet.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .base import PACKAGES_DIR, REGENERATE, Finding, Generated, relative

BUDGETS = "docs/standards/performance.toml"
TABLE = "docs/reference/performance-budgets.md"
ENFORCED = "enforced"
STATUSES = frozenset({ENFORCED, "planned"})
UNITS = frozenset({"us", "ms", "mb"})
CITED = re.compile(r"""budget_limit\(\s*["']([^"']+)["']""")


@dataclass(frozen=True, slots=True)
class Budget:
    """One budget: a limit on one measured quantity."""

    name: str
    limit: float
    unit: str
    status: str
    phase: str
    what: str


class BudgetFileError(ValueError):
    """The budget file cannot be read as a list of complete budgets."""


def load(root: Path) -> list[Budget]:
    """Every budget in the budget file, in file order."""
    try:
        with (root / BUDGETS).open("rb") as handle:
            rows: list[dict[str, Any]] = tomllib.load(handle).get("budget", [])
        return _budgets(rows)
    except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError, ValueError) as error:
        raise BudgetFileError(f"{type(error).__name__}: {error}") from error


def _budgets(rows: list[dict[str, Any]]) -> list[Budget]:
    return [
        Budget(
            name=str(row["name"]),
            limit=float(row["limit"]),
            unit=str(row["unit"]),
            status=str(row["status"]),
            phase=str(row["phase"]),
            what=str(row["what"]),
        )
        for row in rows
    ]


def cited(root: Path) -> dict[str, str]:
    """Budget name -> the benchmark file that measures it."""
    found: dict[str, str] = {}
    for path in sorted((root / PACKAGES_DIR).glob("*/benchmarks/**/*.py")):
        code = "\n".join(
            line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")
        )
        for name in CITED.findall(code):
            found[name] = relative(root, path)
    return found


def _budget_findings(budget: Budget, measured: dict[str, str]) -> list[Finding]:
    findings: list[Finding] = []
    if budget.status not in STATUSES:
        findings.append(Finding(BUDGETS, 1, f"{budget.name}: status must be one of {sorted(STATUSES)}"))
    if budget.unit not in UNITS:
        findings.append(Finding(BUDGETS, 1, f"{budget.name}: unit must be one of {sorted(UNITS)}"))
    if budget.status == ENFORCED and budget.name not in measured:
        findings.append(Finding(BUDGETS, 1, f"{budget.name} is enforced but no benchmark measures it"))
    return findings


def check(root: Path) -> list[Finding]:
    """Budgets without a benchmark, benchmarks without a budget, and malformed entries."""
    try:
        budgets = load(root)
    except BudgetFileError as error:
        return [Finding(BUDGETS, 1, f"cannot read the budget file ({error})")]
    measured = cited(root)
    names = [budget.name for budget in budgets]
    findings = [Finding(BUDGETS, 1, f"{name} is listed twice") for name in sorted(set(names)) if names.count(name) > 1]
    for budget in budgets:
        findings.extend(_budget_findings(budget, measured))
    enforced = {budget.name for budget in budgets if budget.status == ENFORCED}
    findings.extend(
        Finding(path, 1, f"benchmark cites {name!r}, which is not an enforced budget in {BUDGETS}")
        for name, path in measured.items()
        if name not in enforced
    )
    return findings


def table(root: Path) -> Generated:
    """The budget table, generated from the budget file."""
    lines = [
        "# Performance budgets",
        "",
        f"Generated from `{BUDGETS}` by `{REGENERATE}`. Do not edit. The rules are in `docs/standards/performance.md`.",
        "",
        "| Budget | Limit | Status | Phase | What is measured |",
        "|---|---|---|---|---|",
    ]
    try:
        budgets = load(root)
    except BudgetFileError:
        budgets = []  # `check` reports the unreadable file
    lines.extend(
        f"| `{budget.name}` | {budget.limit:g} {budget.unit} | {budget.status} | {budget.phase} | {budget.what} |"
        for budget in budgets
    )
    return Generated(TABLE, "\n".join(lines) + "\n")
