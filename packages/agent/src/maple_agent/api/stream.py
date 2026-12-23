"""One client's event stream: what a listener hears, as server-sent events."""

from __future__ import annotations

import threading

from maple_contracts.api.v1 import EventEnvelope
from maple_core.timing import Clock, Deadline

from ..control import EventListener
from .client import Client
from .settings import ApiLimits

HEARTBEAT = b": nothing new\n\n"


def framed(envelope: EventEnvelope) -> bytes:
    """An event as the contract frames it. JSON escapes line ends, so the data is one line."""
    return f"id: {envelope.seq}\nevent: {envelope.event.type}\ndata: {envelope.model_dump_json()}\n\n".encode()


class EventStream:
    """Writes events until the client has gone, the listener is closed or the API stops."""

    def __init__(
        self,
        client: Client,
        stopping: threading.Event,
        limits: ApiLimits,
        clock: Clock,
    ) -> None:
        self._client = client
        self._stopping = stopping
        self._limits = limits
        self._clock = clock

    def run(self, listener: EventListener) -> None:
        """Send what ``listener`` hears. Raises ``OSError`` when the client is too slow or has gone."""
        heartbeat = Deadline.after(self._limits.heartbeat_s, self._clock)
        while not self._stopping.is_set():
            events = _next_events(listener, self._limits.look_s)
            if not events and (listener.closed or self._client.gone()):
                return
            if events or heartbeat.expired:
                self._client.send(b"".join(map(framed, events)) or HEARTBEAT)
                heartbeat = Deadline.after(self._limits.heartbeat_s, self._clock)
        self._client.send(b"".join(map(framed, listener.drain())))


def _next_events(listener: EventListener, timeout_s: float) -> list[EventEnvelope]:
    """The next event and those that wait behind it; none when nothing came in time."""
    first = listener.get(timeout_s)
    return [] if first is None else [first, *listener.drain()]
