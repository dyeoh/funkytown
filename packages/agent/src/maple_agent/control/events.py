"""Bus events, numbered for listeners outside the bot thread.

The hub hears every contract event on the bus, numbers it, and puts it on each listener's
own bounded queue. A full queue drops its oldest event, so a slow listener never holds up
the publisher; the numbers it reads then jump, which is how it can tell.
"""

from __future__ import annotations

import threading
from types import TracebackType
from uuid import uuid4

from maple_contracts.api.v1 import Event, EventBase, EventEnvelope
from maple_core.bus import DEFAULT_QUEUE_SIZE, EventBus, Subscription
from maple_core.errors import MapleError

MAX_LISTENERS = 16  # each one costs the publishing thread a little

Numbered = tuple[int, Event]


class TooManyListenersError(MapleError):
    """``MAX_LISTENERS`` are already listening."""


class EventListener:
    """One listener's queue. Close it when the listener has gone, or use it in a ``with`` block."""

    def __init__(self, hub: EventHub, queue: Subscription) -> None:
        self._hub = hub
        self._queue = queue

    def __enter__(self) -> EventListener:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self.close()

    @property
    def dropped(self) -> int:
        """Events lost because this listener was too slow."""
        return self._queue.dropped

    def get(self, timeout_s: float) -> EventEnvelope | None:
        """The next event, or None when none came within ``timeout_s``."""
        item: Numbered | None = self._queue.get(timeout_s)
        return None if item is None else self._envelope(item)

    def drain(self) -> list[EventEnvelope]:
        """Every event waiting now, oldest first. Never waits."""
        return [self._envelope(item) for item in self._queue.drain()]

    def close(self) -> None:
        """Stop listening. Events already queued can still be read."""
        self._hub.remove(self._queue)

    def _envelope(self, item: Numbered) -> EventEnvelope:
        # Built here, on the listener's thread, so that the publisher does not pay for it.
        seq, event = item
        return EventEnvelope(stream_id=self._hub.stream_id, seq=seq, event=event)


class EventHub:
    """Numbers the bus's contract events and hands them to the listeners."""

    def __init__(self, bus: EventBus, stream_id: str | None = None) -> None:
        self.stream_id = stream_id or uuid4().hex
        self._lock = threading.Lock()
        self._seq = 0
        self._queues: tuple[Subscription, ...] = ()
        bus.subscribe(EventBase, self._deliver)

    def listen(self, maxsize: int = DEFAULT_QUEUE_SIZE) -> EventListener:
        """A listener that hears every event from now on."""
        queue = Subscription(types=(object,), maxsize=maxsize)
        with self._lock:
            if len(self._queues) >= MAX_LISTENERS:
                raise TooManyListenersError(f"{MAX_LISTENERS} listeners already")
            self._queues = (*self._queues, queue)
        return EventListener(self, queue)

    def remove(self, queue: Subscription) -> None:
        """Forget a listener's queue (no effect when it is not there)."""
        with self._lock:
            self._queues = tuple(kept for kept in self._queues if kept is not queue)

    def _deliver(self, event: Event) -> None:
        with self._lock:  # numbering and queueing together: every queue is in number order
            self._seq += 1
            for queue in self._queues:
                queue.offer((self._seq, event))
