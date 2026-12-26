"""What the check is run with, and why it can end early."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from maple_core.timing import SYSTEM_CLOCK, Clock

from ..api import MemoryReader
from ..api.settings import DEFAULT_PORT, LOOPBACK
from ..control.surface import utc_now
from ..folders import installation
from .child import Child, step_back
from .guard import Floors
from .http_page import Address
from .start import ChildPlan, start_child

LEGACY_ADDRESS = Address(LOOPBACK, 8377)  # module-state: frozen; by number: Windows tries IPv6 for "localhost" first
OUT = Path(r"C:\funkytown\logs\debug\agent")


@dataclass(frozen=True, slots=True)
class Patience:
    """How long each wait may last."""

    legacy_s: float = 120.0  # for the legacy bot's page to answer at all
    farming_s: float = 900.0  # for the baseline's minutes of farming
    agent_s: float = 90.0  # for the agent's API and its event stream, on a slow machine
    look_s: float = 5.0


@dataclass(frozen=True, slots=True)
class Options:
    """What the check is run with. The defaults are a game machine's."""

    minutes: float = 60.0
    legacy: Address = LEGACY_ADDRESS
    agent_port: int = DEFAULT_PORT  # 0: one the system chooses
    data_dir: Path | None = None
    out: Path = OUT
    replay: Path | None = None  # a recording in place of the game, for a trial
    floors: Floors = field(default_factory=Floors)
    patience: Patience = field(default_factory=Patience)


@dataclass(frozen=True, slots=True)
class Surroundings:
    """What tests put their own of in the place of."""

    clock: Clock = SYSTEM_CLOCK
    now: Callable[[], datetime] = lambda: utc_now().astimezone()
    bundle: Callable[[], Path] = installation
    memory: MemoryReader = field(default_factory=MemoryReader)
    step_back: Callable[[], bool] = step_back
    start: Callable[[ChildPlan, Path], Child] = start_child
