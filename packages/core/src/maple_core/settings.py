"""Layered, typed settings: model defaults < TOML file < environment < CLI.

Each service defines one pydantic model (e.g. ``AgentSettings``) and loads it
with ``load_settings``. Environment variables use a prefix and ``__`` for
nesting: ``MAPLE_API__PORT=8377`` sets ``api.port``. Values are parsed as
JSON when possible (``true``, ``8377``, ``["a"]``) and kept as strings
otherwise. Secrets never live here in clear: fields hold ``SecretRef``
strings resolved by ``maple_core.secrets`` (ADR-0006).
"""

from __future__ import annotations

import json
import os
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, TypeVar, cast

import tomli_w
from pydantic import BaseModel, ValidationError

from .errors import SettingsError

M = TypeVar("M", bound=BaseModel)
ENV_NESTING = "__"


def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` into a copy of ``base`` (override wins)."""
    merged = dict(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, Mapping) and isinstance(value, Mapping):
            merged[key] = deep_merge(cast(Mapping[str, Any], current), cast(Mapping[str, Any], value))
        else:
            merged[key] = value
    return merged


def set_dotted(target: dict[str, Any], dotted: str, value: Any) -> None:
    """``set_dotted(d, "api.port", 1)`` -> ``d["api"]["port"] = 1`` (creating dicts)."""
    parts = dotted.split(".")
    node: dict[str, Any] = target
    for part in parts[:-1]:
        child: Any = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = cast(dict[str, Any], child)
    node[parts[-1]] = value


def _parse_env_value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def env_text(name: str, environ: Mapping[str, str] | None = None) -> str | None:
    """One environment variable as it is written; None when it is not set, or holds nothing but spaces.

    For what has to be known before the settings are read, such as the folder their file is in.
    """
    source = os.environ if environ is None else environ
    value = source.get(name, "")
    return value if value.strip() else None


def child_environment(
    passed_on: Iterable[str], changes: Mapping[str, str], environ: Mapping[str, str] | None = None
) -> dict[str, str]:
    """The environment for a program this one starts: the variables of its own that are named, and ``changes``."""
    source = os.environ if environ is None else environ
    return {**{name: source[name] for name in passed_on if name in source}, **changes}


def env_overrides(prefix: str, environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Collect ``{prefix}A__B=value`` variables into ``{"a": {"b": value}}``."""
    source = os.environ if environ is None else environ
    result: dict[str, Any] = {}
    for name, raw in source.items():
        if not name.startswith(prefix):
            continue
        dotted = name[len(prefix) :].lower().replace(ENV_NESTING, ".")
        if dotted:
            set_dotted(result, dotted, _parse_env_value(raw))
    return result


def read_toml(path: Path | None) -> dict[str, Any]:
    """Parse a TOML file; a missing path means "no file layer"."""
    if path is None or not path.exists():
        return {}
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SettingsError(f"cannot read settings file {path}: {exc}") from exc


def _problems(exc: ValidationError) -> str:
    """What is wrong, without the values: somebody may have put a secret where its reference belongs (ADR-0006).

    The pydantic error itself shows them, so it is not chained either.
    """
    errors = exc.errors(include_url=False, include_input=False, include_context=False)
    return "; ".join(f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in errors)


def load_settings(
    model: type[M],
    toml_path: Path | None = None,
    env_prefix: str = "MAPLE_",
    cli: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
) -> M:
    """Build ``model`` from defaults, then TOML, then env, then CLI (dotted keys)."""
    cli_layer: dict[str, Any] = {}
    for dotted, value in (cli or {}).items():
        set_dotted(cli_layer, dotted, value)
    return settings_from(model, read_toml(toml_path), env_overrides(env_prefix, environ), cli_layer)


def settings_from(model: type[M], *layers: Mapping[str, Any]) -> M:
    """Build ``model`` from its defaults and ``layers``, each over the one before it.

    For a caller that has to look at a layer itself: it reads the file once and passes it here.
    """
    data: dict[str, Any] = {}
    for layer in layers:
        data = deep_merge(data, layer)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise SettingsError(f"invalid settings: {_problems(exc)}") from None


def apply_patch(current: M, changes: Mapping[str, Any]) -> M:
    """Return a new, re-validated settings object with dotted ``changes`` applied."""
    data = current.model_dump(mode="python")
    for dotted, value in changes.items():
        set_dotted(data, dotted, value)
    try:
        return type(current).model_validate(data)
    except ValidationError as exc:
        raise SettingsError(f"invalid settings change: {_problems(exc)}") from None


def write_toml(settings: BaseModel, path: Path) -> None:
    """Persist settings as TOML 1.0 via ``tomli-w``, atomically.

    TOML has no null: ``None`` values are dropped recursively (including inside
    lists), which round-trips because optional settings default to ``None``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    data = strip_none(settings.model_dump(mode="json"))
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(tomli_w.dumps(cast(dict[str, Any], data)))
    tmp.replace(path)  # atomic on the same volume


def strip_none(value: Any) -> Any:
    """Recursively remove ``None`` from dicts and lists (TOML cannot represent null)."""
    if isinstance(value, Mapping):
        mapping = cast(Mapping[str, Any], value)
        return {k: strip_none(v) for k, v in mapping.items() if v is not None}
    if isinstance(value, list):
        items = cast(list[Any], value)
        return [strip_none(v) for v in items if v is not None]
    return value
