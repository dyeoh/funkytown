"""From a request line to a handler, by the contract's route table and nothing else."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl

from maple_contracts.api.v1 import AGENT_API_V1, PATH_PARAMETERS, Route
from maple_contracts.common import Contract
from pydantic import TypeAdapter, ValidationError

from .errors import ApiError, invalid, known_names
from .handlers import Handler, Key

MAX_QUERY_FIELDS = 16


class NoQuery(Contract):
    """The query of a route that takes no parameters."""


@dataclass(frozen=True, slots=True)
class Match:
    """The route a request is for, its handler, and what the path's parameters are."""

    route: Route
    handler: Handler
    segments: Mapping[str, str]
    known: frozenset[str] = field(repr=False)  # the names an error about the request may repeat


@dataclass(frozen=True, slots=True)
class Pattern:
    """One route's path, split at its slashes. A parameter has its type, a fixed part has None."""

    route: Route
    handler: Handler
    parts: tuple[tuple[str, TypeAdapter[str] | None], ...] = field(repr=False)
    known: frozenset[str] = field(repr=False)

    def match(self, segments: list[str]) -> Match | None:
        """The match for a path split at its slashes, or None."""
        if len(segments) != len(self.parts):
            return None
        found: dict[str, str] = {}
        for segment, (name, rule) in zip(segments, self.parts, strict=True):
            if rule is not None and _fits(segment, rule):
                found[name] = segment
            elif rule is not None or segment != name:
                return None
        return Match(self.route, self.handler, found, self.known)


class Router:
    """The route table with a handler for each route. It cannot be built with one too few or too many."""

    def __init__(self, handlers: Mapping[Key, Handler], routes: tuple[Route, ...] = AGENT_API_V1) -> None:
        keys = {(route.method, route.path) for route in routes}
        if keys != set(handlers):
            raise ValueError(f"handlers and routes differ: {sorted(keys ^ set(handlers))}")
        self._patterns = tuple(
            Pattern(route, handlers[route.method, route.path], _parts(route.path), _known(route)) for route in routes
        )

    def is_open(self, method: str, path: str) -> bool:
        """True for a route that asks for no token."""
        return any(match.route.auth == "none" and match.route.method == method for match in self._matches(path))

    def find(self, method: str, path: str) -> Match:
        """The route for ``method`` and ``path``, or a 404 or 405."""
        matches = self._matches(path)
        if not matches:
            raise ApiError(404)
        for match in matches:
            if match.route.method == method:
                return match
        raise ApiError(405, allow=", ".join(match.route.method for match in matches))

    def _matches(self, path: str) -> list[Match]:
        segments = path.split("/")  # as it was sent: nothing is decoded
        return [match for pattern in self._patterns if (match := pattern.match(segments)) is not None]


def read_query(match: Match, text: str) -> Contract:
    """The parameters after the ``?``, checked against the route's model; a 422 when they are not valid."""
    try:
        pairs = parse_qsl(
            text, keep_blank_values=True, strict_parsing=bool(text), errors="strict", max_num_fields=MAX_QUERY_FIELDS
        )
    except ValueError as exc:
        raise ApiError(422, ["the query cannot be read"]) from exc
    given = dict(pairs)
    if len(given) != len(pairs):
        raise ApiError(422, ["a query parameter is given twice"])
    model: Any = match.route.query or NoQuery
    try:
        return model.model_validate_strings(given)
    except ValidationError as exc:
        raise invalid(exc, match.known) from exc


def read_body(match: Match, body: bytes) -> Any:
    """The body as the route's request model, read strictly; a 422 when it is not valid."""
    model = match.route.request
    if model is None:
        return None
    try:
        return model.model_validate_json(body, strict=True)
    except ValidationError as exc:
        raise invalid(exc, match.known) from exc


def _known(route: Route) -> frozenset[str]:
    models = [model for model in (route.query, route.request) if model is not None]
    return frozenset[str]().union(*(known_names(model) for model in models))


def _parts(path: str) -> tuple[tuple[str, TypeAdapter[str] | None], ...]:
    return tuple(
        (part.strip("{}"), TypeAdapter[str](PATH_PARAMETERS[part.strip("{}")]))
        if part.startswith("{")
        else (part, None)
        for part in path.split("/")
    )


def _fits(segment: str, rule: TypeAdapter[str]) -> bool:
    try:
        rule.validate_python(segment)
    except ValidationError:
        return False
    return True
