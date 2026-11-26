"""Typed in-process event bus (ADR-002).

* Events are the pydantic classes from ``maple_contracts.api.v1.events`` (or
  any immutable object); subscribers register per event *type*.
* ``subscribe`` handlers run synchronously on the publisher's thread, which is
  often the CaptureThread or BotThread. They MUST be non-blocking O(1) work
  (set a flag, enqueue); anything slower belongs on a ``subscribe_queue``
  consumer. A handler slower than ``SLOW_HANDLER_S`` is logged as a warning.
  An exception in one handler is logged and never breaks the publisher or
  other handlers.
* ``subscribe_queue`` gives a bounded queue for consumers on other threads
  (API WebSocket, recorder). When full the *oldest* event is dropped and
  counted, so a slow consumer can never block the bot.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

Handler = Callable[[Any], None]
DEFAULT_QUEUE_SIZE = 256
SLOW_HANDLER_S = 0.005  # sync handlers slower than this are reported (they stall the publisher)


@dataclass(eq=False)  # identity equality: two subscriptions are never "equal"
class Subscription:
    """A bounded queue of events for one consumer.

    Backed by ``deque(maxlen)`` under a condition variable: appending to a full
    deque atomically discards the oldest item, so drop-oldest is exact even
    with concurrent publishers and consumers (no put/get retry race).
    """

    types: tuple[type, ...]
    maxsize: int = DEFAULT_QUEUE_SIZE
    dropped: int = 0
    _items: deque[Any] = field(init=False)
    _cond: threading.Condition = field(init=False)

    def __post_init__(self) -> None:
        self._items = deque(maxlen=self.maxsize)
        self._cond = threading.Condition()

    def offer(self, event: object) -> None:
        """Enqueue, dropping the oldest event when full (never blocks)."""
        with self._cond:
            if len(self._items) == self.maxsize:
                self.dropped += 1
            self._items.append(event)
            self._cond.notify()

    def get(self, timeout: float) -> Any | None:
        """Next event, or None after ``timeout`` seconds."""
        with self._cond:
            if not self._cond.wait_for(lambda: bool(self._items), timeout):
                return None
            return self._items.popleft()

    def drain(self) -> list[Any]:
        """All currently queued events (non-blocking)."""
        with self._cond:
            items = list(self._items)
            self._items.clear()
            return items


class EventBus:
    """Thread-safe publish/subscribe keyed by event class (with subclass matching)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._handlers: list[tuple[type, Handler]] = []
        self._subscriptions: list[Subscription] = []
        self.published = 0

    def subscribe(self, event_type: type, handler: Handler) -> Callable[[], None]:
        """Call ``handler(event)`` for each published instance of ``event_type``.

        Returns an unsubscribe function.
        """
        entry = (event_type, handler)
        with self._lock:
            self._handlers.append(entry)

        def unsubscribe() -> None:
            with self._lock:
                if entry in self._handlers:
                    self._handlers.remove(entry)

        return unsubscribe

    def subscribe_queue(self, *event_types: type, maxsize: int = DEFAULT_QUEUE_SIZE) -> Subscription:
        """A bounded queue receiving the given event types (all events if none given)."""
        sub = Subscription(types=event_types or (object,), maxsize=maxsize)
        with self._lock:
            self._subscriptions.append(sub)
        return sub

    def unsubscribe_queue(self, sub: Subscription) -> None:
        """Stop delivering to ``sub`` (queued events stay drainable)."""
        with self._lock:
            if sub in self._subscriptions:
                self._subscriptions.remove(sub)

    def publish(self, event: object) -> None:
        """Deliver ``event`` to matching handlers and queues."""
        with self._lock:
            handlers = [h for t, h in self._handlers if isinstance(event, t)]
            subs = [s for s in self._subscriptions if isinstance(event, s.types)]
            self.published += 1
        for handler in handlers:
            self._call(handler, event)
        for sub in subs:
            sub.offer(event)

    @staticmethod
    def _call(handler: Handler, event: object) -> None:
        """Run one sync handler, isolating failures and reporting slow ones."""
        start = time.perf_counter()
        try:
            handler(event)
        except Exception:
            log.exception("event handler failed", extra={"event_type": type(event).__name__})
            return
        elapsed = time.perf_counter() - start
        if elapsed > SLOW_HANDLER_S:
            log.warning(
                "slow sync event handler",
                extra={
                    "event_type": type(event).__name__,
                    "handler": getattr(handler, "__qualname__", repr(handler)),
                    "elapsed_ms": round(elapsed * 1000, 2),
                },
            )
