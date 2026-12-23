"""Which types a value sent with a command may have, and reading such a value strictly.

A plain type is a boolean, a number with a lower and an upper bound, a fixed choice (an enum
or a literal), an ``Identifier``, or a choice between those and None. No value of a plain
type can hold a command line, a file path, code or a structure (ADR-0007).

The type annotations themselves are read, not a JSON schema made from them, because a field
can put anything into its schema. Whatever is not known to be plain is not plain. Nothing is
followed into another model, so a model that refers to itself is simply refused.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Iterator
from enum import Enum
from types import NoneType, UnionType
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from maple_contracts.common import IDENTIFIER_MAX_LENGTH, Contract, Identifier, OpenEnum
from pydantic.fields import FieldInfo

PLAIN_RULE = "a boolean, a number with both bounds, a fixed choice or an Identifier"
IDENTIFIER_RULES = get_args(Identifier)[1:]
LOWER_BOUNDS = ("ge", "gt")
UPPER_BOUNDS = ("le", "lt")
NUMBER_RULES = frozenset({"Ge", "Gt", "Le", "Lt", "AllowInfNan"})  # by name: they are annotated_types' classes


def model_problem(model: type[Contract]) -> str | None:
    """Why ``model`` may not describe an action's arguments, or None when it may."""
    if model.model_config != Contract.model_config:
        return "its model must have the configuration of Contract, which refuses unknown arguments"
    for name, field in model.model_fields.items():
        if len(name) > IDENTIFIER_MAX_LENGTH or field.alias is not None or field.validation_alias is not None:
            return f"argument {name[:IDENTIFIER_MAX_LENGTH]!r} needs a short name and no alias"
        if not is_plain(field.annotation, field.metadata):
            return f"argument {name!r} must be {PLAIN_RULE}"
    return None


def is_plain(annotation: Any, metadata: Iterable[Any] = ()) -> bool:
    """True when ``annotation``, with the constraints in ``metadata``, is a plain type."""
    rules = tuple(_flat(metadata))
    origin = get_origin(annotation)
    if origin is Annotated:
        base, *more = get_args(annotation)
        return is_plain(base, (*more, *rules))
    if annotation in (int, float, str):
        return rules == IDENTIFIER_RULES if annotation is str else _is_bounded(rules)
    if rules:
        return False  # a constraint, a validator or a schema of its own where none is needed
    if origin in (Union, UnionType):
        return all(is_plain(option) for option in get_args(annotation))
    if origin is Literal:
        return all(_is_plain_value(value) for value in get_args(annotation))
    return annotation in (None, NoneType, bool) or _is_plain_enum(annotation)


def strict_json(value: object) -> str:
    """``value`` as JSON text, to be validated strictly; ``ValueError`` when it is not plain JSON."""
    try:
        return json.dumps(value, allow_nan=False)
    except (TypeError, RecursionError) as exc:
        raise ValueError(f"not JSON: {type(exc).__name__}") from exc


def _flat(metadata: Iterable[Any]) -> Iterator[Any]:
    """The constraints, with those inside a ``Field(...)`` taken out of it."""
    for item in metadata:
        if isinstance(item, FieldInfo):
            yield from item.metadata
        else:
            yield item


def _is_bounded(rules: tuple[Any, ...]) -> bool:
    if any(type(rule).__name__ not in NUMBER_RULES for rule in rules):
        return False
    return _has_bound(rules, LOWER_BOUNDS) and _has_bound(rules, UPPER_BOUNDS)


def _has_bound(rules: tuple[Any, ...], names: tuple[str, ...]) -> bool:
    bounds = [getattr(rule, name) for rule in rules for name in names if hasattr(rule, name)]
    return any(math.isfinite(bound) for bound in bounds)


def _is_plain_enum(annotation: Any) -> bool:
    if not isinstance(annotation, type) or not issubclass(annotation, Enum) or issubclass(annotation, OpenEnum):
        return False  # an OpenEnum would take any text as UNKNOWN
    return all(_is_plain_value(member.value) for member in annotation)


def _is_plain_value(value: object) -> bool:
    return value is None or isinstance(value, (bool, int, str)) or (isinstance(value, float) and math.isfinite(value))
