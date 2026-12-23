"""The local API (ADR-0007): the control surface on the network, with the standard library only.

``LocalApi`` serves exactly the contract's route table ``AGENT_API_V1``. It reaches the agent
through ``ApiSources`` alone, on threads of its own, and the agent runs the same without it.
"""

from .errors import ApiError
from .files import DebugFiles, OpenFile
from .machine import MemoryReader
from .metrics import Metric
from .server import LocalApi
from .settings import ApiLimits, ApiSettings
from .sources import ApiSources, FileSource, FrameSource, LogSource
from .version import read_version

__all__ = [
    "ApiError",
    "ApiLimits",
    "ApiSettings",
    "ApiSources",
    "DebugFiles",
    "FileSource",
    "FrameSource",
    "LocalApi",
    "LogSource",
    "MemoryReader",
    "Metric",
    "OpenFile",
    "read_version",
]
