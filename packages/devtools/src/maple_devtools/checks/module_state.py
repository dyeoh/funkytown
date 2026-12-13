"""No state and no work at module level (CONTRIBUTING: no globals or module singletons).

A module may hold imports, definitions and constants. Anything that runs at
import, a lower-case module variable, a mutable container or an object built
at import is a finding, as is assigning to an attribute or an item of an
existing object. Instances of a frozen dataclass defined in the same module
are constants. A deliberate exception carries a comment within the statement:
``# module-state: <why this is safe>``.
"""

from __future__ import annotations

import ast
from pathlib import Path

from .base import Finding, package_sources, parse, relative

ESCAPE = "# module-state:"
LOGGER_NAME = "log"
ALWAYS_ALLOWED = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
MUTABLE_LITERALS = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
MUTABLE_OK = frozenset({"__all__"})
PURE_CALLS = frozenset(
    {
        "frozenset",
        "tuple",
        "range",
        "TypeVar",
        "ParamSpec",
        "NewType",
        "get_logger",
        "re.compile",
        "Path",
        "MappingProxyType",
        "struct.Struct",
    }
)
GUARDS = frozenset({"TYPE_CHECKING", "__name__", "sys.platform"})
DATACLASS_NAMES = frozenset({"dataclass", "dataclasses.dataclass"})


def _is_constant_name(name: str) -> bool:
    bare = name.lstrip("_")
    return name.startswith("__") or name == LOGGER_NAME or bare[:1].isupper()


def _is_guard(test: ast.expr) -> bool:
    subject = test.left if isinstance(test, ast.Compare) else test
    return ast.unparse(subject) in GUARDS


def _targets(node: ast.Assign | ast.AnnAssign) -> list[ast.expr]:
    return node.targets if isinstance(node, ast.Assign) else [node.target]


def _names(target: ast.expr) -> list[str] | None:
    """The names ``target`` binds (unpacking included), or None when it is not a plain binding."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        parts = [_names(element) for element in target.elts]
        return None if any(part is None for part in parts) else [name for part in parts if part for name in part]
    return None  # an attribute or an item: it changes an existing object


def _has_mutable(value: ast.expr) -> bool:
    """True for a mutable container literal, alone or inside a tuple."""
    if isinstance(value, MUTABLE_LITERALS):
        return True
    return isinstance(value, ast.Tuple) and any(_has_mutable(element) for element in value.elts)


def _is_frozen(decorator: ast.expr) -> bool:
    if not isinstance(decorator, ast.Call) or ast.unparse(decorator.func) not in DATACLASS_NAMES:
        return False
    return any(
        k.arg == "frozen" and isinstance(k.value, ast.Constant) and k.value.value is True for k in decorator.keywords
    )


def frozen_dataclasses(module: ast.Module) -> frozenset[str]:
    """Names of the frozen dataclasses the module defines: their instances are constants."""
    classes = [node for node in module.body if isinstance(node, ast.ClassDef)]
    return frozenset(node.name for node in classes if any(_is_frozen(d) for d in node.decorator_list))


def _value_problem(names: list[str], value: ast.expr | None, pure: frozenset[str]) -> str | None:
    if value is not None and _has_mutable(value) and not set(names) <= MUTABLE_OK:
        return "a mutable container at module level: use a tuple, frozenset or MappingProxyType"
    calls = value.elts if isinstance(value, ast.Tuple) else [value]
    for call in calls:
        if isinstance(call, ast.Call) and ast.unparse(call.func) not in pure:
            return f"`{ast.unparse(call.func)}(...)` is built at import: inject it, or mark why it is immutable"
    return None


def _assignment_problem(node: ast.Assign | ast.AnnAssign, pure: frozenset[str]) -> str | None:
    names: list[str] = []
    for target in _targets(node):
        bound = _names(target)
        if bound is None:
            return "this changes an object at import: move it into a function"
        names.extend(bound)
    lowered = [name for name in names if not _is_constant_name(name)]
    if lowered:
        return f"module variable `{lowered[0]}`: module level holds constants only (UPPER_CASE)"
    return _value_problem(names, node.value, pure)


def _problem(node: ast.stmt, pure: frozenset[str]) -> str | None:
    if isinstance(node, ALWAYS_ALLOWED):
        return None
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        return None  # a docstring
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        return _assignment_problem(node, pure)
    return "this statement runs at import: move it into a function"


def _statements(body: list[ast.stmt]) -> list[ast.stmt]:
    """Top-level statements, looking inside ``if TYPE_CHECKING`` and platform guards."""
    flat: list[ast.stmt] = []
    for node in body:
        if isinstance(node, ast.If) and _is_guard(node.test):
            if ast.unparse(node.test).startswith("__name__"):
                continue  # the script entry point
            flat.extend(_statements(node.body) + _statements(node.orelse))
        else:
            flat.append(node)
    return flat


def check(root: Path) -> list[Finding]:
    """Module-level state and import-time work in package sources."""
    findings: list[Finding] = []
    for path in package_sources(root):
        lines = path.read_text(encoding="utf-8").splitlines()
        module = parse(path)
        pure = PURE_CALLS | frozen_dataclasses(module)
        for node in _statements(module.body):
            problem = _problem(node, pure)
            written = "\n".join(lines[node.lineno - 1 : node.end_lineno or node.lineno])
            if problem and ESCAPE not in written:
                findings.append(Finding(relative(root, path), node.lineno, problem))
    return findings
