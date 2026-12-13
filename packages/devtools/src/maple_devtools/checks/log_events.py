"""Log calls follow ``docs/standards/logging.md``, and the event catalogue is generated from them.

A log call is ``log.<level>("subsystem.event_name", field=value, ...)``: a fixed
dotted name, data in keyword fields. Formatted messages, positional data and
``extra=`` make a log line impossible to filter, so they are findings.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from .base import REGENERATE, Finding, Generated, package_sources, parse, relative

CATALOGUE = "docs/reference/log-events.md"
LEVELS = frozenset({"debug", "info", "warning", "error", "critical", "exception"})
LOGGER_WORDS = frozenset({"log", "logger"})
LOGGER_SUFFIXES = ("_log", "_logger")  # audit_log, self._round_logger; not `dialog` or `catalog`
BIND_METHODS = frozenset({"bind", "new"})  # log.bind(...).info(...) is still a log call
EVENT_NAME = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
SECRET_FIELDS = frozenset({"password", "secret", "token", "otp", "pin", "pic", "api_key"})
PERSONAL_FIELDS = frozenset({"account", "username", "user", "email", "character", "char_name", "character_name"})


@dataclass(frozen=True, slots=True)
class LogCall:
    """One log call found in package code."""

    path: str
    line: int
    level: str
    event: str | None  # None when the first argument is not a plain string
    fields: tuple[str, ...]
    positional: int
    unpacked: bool  # fields passed as **mapping cannot be checked


def _is_logger(node: ast.expr) -> bool:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in BIND_METHODS:
        return _is_logger(node.func.value)
    name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""
    bare = name.lower().lstrip("_")
    return bare in LOGGER_WORDS or bare.endswith(LOGGER_SUFFIXES)


def _as_log_call(node: ast.AST, where: str) -> LogCall | None:
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return None
    if node.func.attr not in LEVELS or not _is_logger(node.func.value):
        return None
    first = node.args[0] if node.args else None
    event = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
    fields = tuple(sorted(keyword.arg for keyword in node.keywords if keyword.arg))
    unpacked = any(keyword.arg is None for keyword in node.keywords)
    return LogCall(where, node.lineno, node.func.attr, event, fields, len(node.args), unpacked)


def log_calls(root: Path) -> list[LogCall]:
    """Every log call in package sources, in file and line order."""
    calls: list[LogCall] = []
    for path in package_sources(root):
        where = relative(root, path)
        found = (_as_log_call(node, where) for node in ast.walk(parse(path)))
        calls.extend(sorted((call for call in found if call), key=lambda call: call.line))
    return calls


def _call_findings(call: LogCall) -> list[Finding]:
    findings: list[Finding] = []
    if call.event is None:
        findings.append(Finding(call.path, call.line, "the event must be a plain string, not a formatted message"))
    elif not EVENT_NAME.match(call.event):
        findings.append(
            Finding(call.path, call.line, f"event {call.event!r} is not a dotted lower-case name (subsystem.what)")
        )
    if call.positional > 1:
        findings.append(Finding(call.path, call.line, "pass data as keyword fields, not positional arguments"))
    if "extra" in call.fields:
        findings.append(Finding(call.path, call.line, "pass fields as keywords, not through extra="))
    if call.unpacked:
        findings.append(Finding(call.path, call.line, "name each field: a **mapping hides what is logged"))
    findings.extend(
        Finding(call.path, call.line, f"field {name!r} would log who the player is: use the agent id")
        for name in call.fields
        if name in PERSONAL_FIELDS
    )
    findings.extend(
        Finding(call.path, call.line, f"field {name!r} would log a secret")
        for name in call.fields
        if name in SECRET_FIELDS
    )
    return findings


def check(root: Path) -> list[Finding]:
    """Log calls that break the logging standard."""
    return [finding for call in log_calls(root) for finding in _call_findings(call)]


def catalogue(root: Path) -> Generated:
    """The catalogue of every log event, generated from the code."""
    rows = sorted(
        {
            (call.event, call.level, call.path, ", ".join(f"`{name}`" for name in call.fields))
            for call in log_calls(root)
            if call.event
        }
    )
    lines = [
        "# Log events",
        "",
        f"Generated from the code by `{REGENERATE}`. Do not edit. The rules are in `docs/standards/logging.md`.",
        "",
        "| Event | Level | Where | Fields |",
        "|---|---|---|---|",
    ]
    lines.extend(f"| `{event}` | {level} | `{path}` | {fields} |" for event, level, path, fields in rows)
    return Generated(CATALOGUE, "\n".join(lines) + "\n")
