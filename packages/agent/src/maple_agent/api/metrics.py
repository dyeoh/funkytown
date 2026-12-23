"""Measurements as Prometheus text (exposition format 0.0.4)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Metric:
    """One measurement. Metrics of one name share its help and kind, and differ in their labels."""

    name: str  # with its unit, as in ``maple_capture_latency_p95_ms``
    help: str
    value: float
    labels: tuple[tuple[str, str], ...] = ()
    kind: Literal["gauge", "counter"] = "gauge"


def render(metrics: Iterable[Metric]) -> str:
    """The metrics as text, those of one name together, in the order the names first come."""
    groups: dict[str, list[Metric]] = {}
    for metric in metrics:
        groups.setdefault(metric.name, []).append(metric)
    lines: list[str] = []
    for name, group in groups.items():
        lines.append(f"# HELP {name} {_escaped(group[0].help)}")
        lines.append(f"# TYPE {name} {group[0].kind}")
        lines.extend(_sample(metric) for metric in group)
    return "".join(f"{line}\n" for line in lines)


def _sample(metric: Metric) -> str:
    labels = ",".join(f'{name}="{_quoted(value)}"' for name, value in metric.labels)
    return f"{metric.name}{{{labels}}} {float(metric.value)!r}" if labels else f"{metric.name} {float(metric.value)!r}"


def _escaped(text: str) -> str:
    return text.replace("\\", "\\\\").replace("\n", "\\n")


def _quoted(text: str) -> str:
    return _escaped(text).replace('"', '\\"')
