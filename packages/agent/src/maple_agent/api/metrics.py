"""Measurements as Prometheus text (exposition format 0.0.4)."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

METRIC_NAME = re.compile(r"[a-zA-Z_:][a-zA-Z0-9_:]*")
LABEL_NAME = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")


@dataclass(frozen=True, slots=True)
class Metric:
    """One measurement. Metrics of one name share its help and kind, and differ in their labels."""

    name: str  # with its unit, as in ``maple_capture_latency_p95_ms``
    help: str
    value: float
    labels: tuple[tuple[str, str], ...] = ()
    kind: Literal["gauge", "counter"] = "gauge"

    def __post_init__(self) -> None:
        names = [name for name, _ in self.labels]
        if not METRIC_NAME.fullmatch(self.name) or len(set(names)) != len(names):
            raise ValueError(f"no metric can be called {self.name!r} with labels {names}")
        if not all(LABEL_NAME.fullmatch(name) and not name.startswith("__") for name in names):
            raise ValueError(f"not all of {names} can be labels")


def render(metrics: Iterable[Metric]) -> str:
    """The metrics as text, those of one name together, in the order the names first come."""
    groups: dict[str, list[Metric]] = {}
    for metric in metrics:
        group = groups.setdefault(metric.name, [])
        group.append(metric)
        if (metric.help, metric.kind) != (group[0].help, group[0].kind):
            raise ValueError(f"two metrics {metric.name!r} differ in their help or kind")
    lines: list[str] = []
    for name, group in groups.items():
        lines.append(f"# HELP {name} {_escaped(group[0].help)}")
        lines.append(f"# TYPE {name} {group[0].kind}")
        lines.extend(_sample(metric) for metric in group)
    return "".join(f"{line}\n" for line in lines)


def _sample(metric: Metric) -> str:
    labels = ",".join(f'{name}="{_quoted(value)}"' for name, value in metric.labels)
    return f"{metric.name}{{{labels}}} {_number(metric.value)}" if labels else f"{metric.name} {_number(metric.value)}"


def _number(value: float) -> str:
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    return repr(float(value))


def _escaped(text: str) -> str:
    return text.replace("\\", "\\\\").replace("\n", "\\n")


def _quoted(text: str) -> str:
    return _escaped(text).replace('"', '\\"')
