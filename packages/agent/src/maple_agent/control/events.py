"""Bus events, numbered for listeners outside the bot thread.

The hub hears every contract event on the bus, numbers it, and puts it on each listener's
own bounded queue. A full queue drops its oldest event, so a slow listener never holds up
the publisher; the numbers it reads then jump, which is how it can tell.

Two locks, so that a publisher never waits for somebody who comes or goes: ``_numbering``
is taken only to number an event and queue it, ``_membership`` only to change the tuple of
queues, which is replaced and never changed. A listener shares nothing with a publisher
but its own queue's lock, held to take one event or to swap the whole queue out.
"""

from __future__ import annotations

import re
import threading
from types import TracebackType
from uuid import uuid4

from maple_contracts.api.v1 import EVENT_TYPES, Event, EventEnvelope
from maple_contracts.common import IDENTIFIER_MAX_LENGTH, IDENTIFIER_PATTERN
from maple_core.bus import DEFAULT_QUEUE_SIZE, EventBus, Subscription
from maple_core.errors import MapleError

MAX_LISTENERS = 16  # each one costs the publishing thread a little
MAX_QUEUE_SIZE = 4096

Numbered = tuple[int, Event]


class TooManyListenersError(MapleError):
    """``MAX_LISTENERS`` are already listening."""


class EventListener:
    """One listener's queue.

    Whoever opens one closes it, in a ``with`` block or in ``finally``: a listener that is
    left open keeps its place and its queue, and costs every event a little, until the hub
    is closed.
    """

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

    @property
    def closed(self) -> bool:
        """True once this listener or the hub is closed: nothing more will come."""
        return self._queue.closed

    def get(self, timeout_s: float) -> EventEnvelope | None:
        """The next event; None when none came within ``timeout_s``, or at once when closed and empty."""
        item: Numbered | None = self._queue.get(timeout_s)
        return None if item is None else self._envelope(item)

    def drain(self) -> list[EventEnvelope]:
        """Every event waiting now, oldest first. Never waits for one."""
        return [self._envelope(item) for item in self._queue.drain()]

    def close(self) -> None:
        """Stop listening and wake a waiting ``get``. Events already queued can still be read."""
        self._hub.remove(self._queue)

    def _envelope(self, item: Numbered) -> EventEnvelope:
        # Built here, on the listener's thread, so that the publisher does not pay for it.
        seq, event = item
        return EventEnvelope(stream_id=self._hub.stream_id, seq=seq, event=event)


class EventHub:
    """Numbers the bus's contract events and hands them to the listeners."""

    def __init__(self, bus: EventBus, stream_id: str | None = None) -> None:
        self.stream_id = uuid4().hex if stream_id is None else stream_id
        if len(self.stream_id) > IDENTIFIER_MAX_LENGTH or not re.fullmatch(IDENTIFIER_PATTERN, self.stream_id):
            raise ValueError(f"{stream_id!r} is not an identifier")
        self._numbering = threading.Lock()
        self._membership = threading.Lock()
        self._seq = 0
        self._queues: tuple[Subscription, ...] = ()
        self._closed = False
        self._unsubscribe = [bus.subscribe(event_type, self._deliver) for event_type in EVENT_TYPES]

    @property
    def seq(self) -> int:
        """Number of the newest event; 0 before the first. Takes no lock."""
        return self._seq

    def listen(self, maxsize: int = DEFAULT_QUEUE_SIZE) -> EventListener:
        """A listener that hears every event from now on. A closed hub gives a closed one."""
        if not 1 <= maxsize <= MAX_QUEUE_SIZE:
            raise ValueError(f"a listener's queue holds 1 to {MAX_QUEUE_SIZE} events, not {maxsize}")
        queue = Subscription(types=EVENT_TYPES, maxsize=maxsize)
        with self._membership:
            if self._closed:
                queue.close()
            elif len(self._queues) >= MAX_LISTENERS:
                raise TooManyListenersError(
                    f"{MAX_LISTENERS} listeners are open: whoever opens one must close it when its client has gone"
                )
            else:
                self._queues = (*self._queues, queue)
        return EventListener(self, queue)

    def remove(self, queue: Subscription) -> None:
        """Forget a listener's queue and close it."""
        with self._membership:
            self._queues = tuple(kept for kept in self._queues if kept is not queue)
        queue.close()

    def close(self) -> None:
        """Stop hearing the bus, and close every listener."""
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        with self._membership:
            self._closed = True
            queues, self._queues = self._queues, ()
        for queue in queues:
            queue.close()

    def _deliver(self, event: Event) -> None:
        with self._numbering:  # numbering and queueing together: every queue is in number order
            self._seq += 1
            for queue in self._queues:
                queue.offer((self._seq, event))
