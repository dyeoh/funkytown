"""The control surface (ADR-0007): commands in, snapshots and events out.

``ControlSurface`` joins the three. The local API gets it as a ``ControlClient``, which
has only what may be called from outside the bot thread; the bot loop calls ``run_next``
and ``publish_snapshot``. Nothing here opens a socket or starts a thread.
"""

from .events import EventHub, EventListener, TooManyListenersError
from .ledger import CommandLedger, LedgerLimits
from .registry import (
    Action,
    CommandContext,
    CommandFailedError,
    CommandHandler,
    CommandRefusedError,
    CommandRegistry,
    Done,
    RegistrationError,
)
from .snapshots import SnapshotSlot
from .surface import ControlClient, ControlOptions, ControlSurface, WrongThreadError

__all__ = [
    "Action",
    "CommandContext",
    "CommandFailedError",
    "CommandHandler",
    "CommandLedger",
    "CommandRefusedError",
    "CommandRegistry",
    "ControlClient",
    "ControlOptions",
    "ControlSurface",
    "Done",
    "EventHub",
    "EventListener",
    "LedgerLimits",
    "RegistrationError",
    "SnapshotSlot",
    "TooManyListenersError",
    "WrongThreadError",
]
