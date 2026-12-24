"""One client's event stream: what a listener hears, as server-sent events."""

from __future__ import annotations

import threading
from collections.abc import Callable

from maple_contracts.api.v1 import EventEnvelope
from maple_core.timing import Clock, Deadline

from ..control import EventListener
from .client import Client
from .settings import ApiLimits

HEARTBEAT = b": nothing new\n\n"
BATCH_EVENTS = 64
BATCH_BYTES = 64 * 1024  # a batch ends with the event that reaches this
UNNAMED = "unknown"


def framed(envelope: EventEnvelope) -> bytes:
    """An event as the contract frames it. JSON escapes line ends, so the data is one line."""
    kind = envelope.event.type
    name = kind if kind.isascii() and kind.isidentifier() else UNNAMED  # a line end in it would forge a field
    return f"id: {envelope.seq}\nevent: {name}\ndata: {envelope.model_dump_json()}\n\n".encode()


class EventStream:
    """Writes events until the client has gone, its token is replaced, the listener is closed or the API stops."""

    def __init__(self, client: Client, stopping: threading.Event, limits: ApiLimits, clock: Clock) -> None:
        self._client = client
        self._stopping = stopping
        self._limits = limits
        self._clock = clock

    def run(self, listener: EventListener, admitted: Callable[[], bool]) -> None:
        """Send what ``listener`` hears, for as long as the client is ``admitted``.

        Raises ``OSError`` when the client is too slow or has gone.
        """
        heartbeat = Deadline.after(self._limits.heartbeat_s, self._clock)
        if not admitted():
            return
        while not self._stopping.is_set():
            events = next_batch(listener, self._limits.look_s)
            if not admitted():
                return
            if not events and (listener.closed or self._client.gone()):
                return
            if events or heartbeat.expired:
                self._client.send(events or HEARTBEAT)
                heartbeat = Deadline.after(self._limits.heartbeat_s, self._clock)
        for _ in range(self._limits.stream_queue):  # what waited when the stop came, and no more
            events = next_batch(listener, 0.0)
            if not events or not admitted():
                return
            self._client.send(events)


def next_batch(listener: EventListener, timeout_s: float) -> bytes:
    """The next event and those that wait behind it, up to a size; nothing when none came in time.

    The rest stays in the listener's queue, which is bounded: a client that is far behind costs a
    batch of memory, and not its whole backlog as text.
    """
    frames: list[bytes] = []
    size = 0
    while size < BATCH_BYTES and len(frames) < BATCH_EVENTS:
        envelope = listener.get(0.0 if frames else timeout_s)
        if envelope is None:
            break
        frames.append(framed(envelope))
        size += len(frames[-1])
    return b"".join(frames)
