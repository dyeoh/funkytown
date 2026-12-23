"""What the API reads from: small typed interfaces, all of them read-only.

The agent core (roadmap R6) gives the real ones. Each is called on the API's threads, several
at once, so each is safe to call from any thread, takes nothing the bot thread waits for,
and hands out what no longer changes.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

from maple_contracts.api.v1 import DebugFilesResponse, MemoryResponse
from maple_contracts.common import VersionInfo
from maple_vision.frames import Image

from ..control import ControlClient
from .files import OpenFile
from .machine import MemoryReader
from .metrics import Metric


class LogSource(Protocol):
    """The newest log records: the ring buffer ``configure_logging`` returns is one."""

    def tail(self, lines: int) -> list[dict[str, Any]]:
        """The newest ``lines`` records, oldest first."""
        ...


class FrameSource(Protocol):
    """The newest pictures, in the capture's colours (BGR). They are never changed after they are given out."""

    def screenshot(self) -> Image | None:
        """The game's client area; None when there is no frame."""
        ...

    def minimap(self) -> Image | None:
        """The minimap's part of it; None when it has not been found."""
        ...


class FileSource(Protocol):
    """The saved files (``DebugFiles``)."""

    def listing(self) -> DebugFilesResponse:
        """File names by ``<root>/<folder>``, as many as the contract allows."""
        ...

    def open(self, root: str, folder: str, name: str) -> OpenFile | None:
        """One file of the listing, which the caller closes, or None."""
        ...


@dataclass(frozen=True, slots=True)
class ApiSources:
    """Everything the API can reach. It is given nothing else of the agent."""

    control: ControlClient
    version: VersionInfo
    logs: LogSource
    frames: FrameSource
    files: FileSource
    metrics: Callable[[], Iterable[Metric]]
    memory: Callable[[int], MemoryResponse] = field(default_factory=lambda: MemoryReader().read)
