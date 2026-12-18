"""Private names stay private (README: naming conventions).

Three rules that ruff does not cover:

- **Private methods per class.** A class holds at most ``MAX_PRIVATE_METHODS``
  private methods (``_name``; dunder methods do not count). More means the
  class does several jobs: split it into collaborators with public methods.
  A class that was over the cap when the cap was set carries a marker on its
  ``class`` line, ``# private-methods: N (why)``. It may not grow past ``N``,
  and the marker must go once the class is within the cap.
- **Private imports inside a package.** No module imports another module's
  ``_name``. Ruff ``PLC2701`` catches this across packages only; this check
  covers relative imports and imports within the same top-level package.
  Importing a private *module* (``from . import _impl``) is fine.
- **Used parameters have no leading underscore.** ``_name`` marks an unused
  parameter. Ruff ``RUF052`` checks local variables only.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from .base import Finding, package_dirs, package_sources, parse, relative

MAX_PRIVATE_METHODS = 10
MARKER = re.compile(r"#\s*private-methods:\s*(?P<ceiling>\d+)\s*\((?P<why>[^)]+)\)")
MARKER_START = "private-methods:"
METHODS = (ast.FunctionDef, ast.AsyncFunctionDef)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
TOP_LEVEL_PART = 3  # packages / <dir> / src / <top-level>: the import name is the fourth part


def is_private(name: str) -> bool:
    """True for ``_name`` and ``__name``; dunder names such as ``__init__`` are not private."""
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def private_methods(node: ast.ClassDef) -> list[str]:
    """The private methods defined directly in ``node``."""
    return [item.name for item in node.body if isinstance(item, METHODS) and is_private(item.name)]


def _classes(body: list[ast.stmt], prefix: str = "") -> list[tuple[str, ast.ClassDef]]:
    """Every class in ``body`` with its dotted name, nested classes included."""
    found: list[tuple[str, ast.ClassDef]] = []
    for node in body:
        if isinstance(node, ast.ClassDef):
            name = f"{prefix}{node.name}"
            found.append((name, node))
            found.extend(_classes(node.body, f"{name}."))
    return found


def _method_problem(name: str, count: int, header: str) -> str | None:
    """What is wrong with ``count`` private methods in class ``name``, given its ``class`` line."""
    marker = MARKER.search(header)
    if marker is None and MARKER_START in header:
        return "write the marker as `# private-methods: N (why)`"
    if marker is None:
        if count <= MAX_PRIVATE_METHODS:
            return None
        return (
            f"`{name}` has {count} private methods (cap {MAX_PRIVATE_METHODS}): "
            "split it into collaborators with public methods"
        )
    ceiling = int(marker.group("ceiling"))
    if count <= MAX_PRIVATE_METHODS:
        return f"`{name}` is within the cap now ({count}): remove its private-methods marker"
    if count > ceiling:
        return f"`{name}` has {count} private methods, more than its marker allows ({ceiling}): split it, not grow it"
    return None


def _method_findings(root: Path, path: Path, module: ast.Module, lines: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    for name, node in _classes(module.body):
        problem = _method_problem(name, len(private_methods(node)), lines[node.lineno - 1])
        if problem:
            findings.append(Finding(relative(root, path), node.lineno, problem))
    return findings


def _source_folders(root: Path, path: Path, node: ast.ImportFrom) -> list[Path]:
    """The folders the import ``node`` in ``path`` may name, for telling a submodule from a name."""
    parts = node.module.split(".") if node.module else []
    if node.level == 0:
        return [package / "src" / Path(*parts) for package in package_dirs(root)]
    base = path.parent
    for _ in range(node.level - 1):
        base = base.parent
    return [base.joinpath(*parts)]


def _is_module(folders: list[Path], name: str) -> bool:
    return any((folder / f"{name}.py").is_file() or (folder / name / "__init__.py").is_file() for folder in folders)


def _own_top_level(root: Path, path: Path) -> str:
    """The top-level import name ``path`` belongs to: ``maple_core`` for ``packages/core/src/maple_core/x.py``."""
    parts = Path(relative(root, path)).parts  # packages / <dir> / src / <top-level> / ...
    if len(parts) <= TOP_LEVEL_PART:
        return ""
    return parts[TOP_LEVEL_PART]


def _inside_package(root: Path, path: Path, node: ast.ImportFrom) -> bool:
    """True for a relative import, or an absolute one into the package ``path`` belongs to."""
    return node.level > 0 or (node.module or "").split(".")[0] == _own_top_level(root, path)


def _private_imports(root: Path, path: Path, node: ast.ImportFrom) -> list[str]:
    """The private names ``node`` imports that are not modules."""
    folders = _source_folders(root, path, node)
    return [alias.name for alias in node.names if is_private(alias.name) and not _is_module(folders, alias.name)]


def _import_findings(root: Path, path: Path, module: ast.Module) -> list[Finding]:
    imports = [node for node in ast.walk(module) if isinstance(node, ast.ImportFrom)]
    findings: list[Finding] = []
    for node in imports:
        if not _inside_package(root, path, node):
            continue  # across packages: ruff PLC2701
        source = "." * node.level + (node.module or "")
        findings.extend(
            Finding(
                relative(root, path),
                node.lineno,
                f"imports `{name}`, a private name of `{source}`: make it public or move the code that needs it",
            )
            for name in _private_imports(root, path, node)
        )
    return findings


def used_private_parameters(function: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> list[str]:
    """The parameters of ``function`` named ``_x`` that its body reads (``_`` alone is always unused)."""
    arguments = function.args
    every = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]
    private = [item.arg for item in every if item is not None and is_private(item.arg) and item.arg != "_"]
    body = function.body if isinstance(function.body, list) else [function.body]
    read = {node.id for statement in body for node in ast.walk(statement) if isinstance(node, ast.Name)}
    return [name for name in private if name in read]


def _parameter_findings(root: Path, path: Path, module: ast.Module) -> list[Finding]:
    functions = [node for node in ast.walk(module) if isinstance(node, FUNCTIONS)]
    return [
        Finding(relative(root, path), function.lineno, f"parameter `{name}` is used: drop the leading underscore")
        for function in functions
        for name in used_private_parameters(function)
    ]


def check(root: Path) -> list[Finding]:
    """Classes over the private-method cap, private names imported within a package, used ``_x`` parameters."""
    findings: list[Finding] = []
    for path in package_sources(root):
        module = parse(path)
        lines = path.read_text(encoding="utf-8").splitlines()
        findings.extend(_method_findings(root, path, module, lines))
        findings.extend(_import_findings(root, path, module))
        findings.extend(_parameter_findings(root, path, module))
    return findings
