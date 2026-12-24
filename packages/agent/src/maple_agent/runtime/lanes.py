"""What other threads want of the bot thread, in three priority lanes (ADR-0003).

A watcher or a solver hands in an ``Intent`` and goes on; the bot thread takes the intents one by
one, the most urgent lane first. A CRITICAL intent does two things at once, on the thread that
hands it in: it fires the abort token of whatever the bot thread is running, which wakes every
wait of that step, and it throws the queued GAMEPLAY intents away. Letting go of the keys is the
bot thread's own first act after that, because no other thread sends input.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass
from enum import IntEnum

from maple_core.timing import AbortToken

LANE_CAPACITY = 32


class Lane(IntEnum):
    """How urgent an intent is. The lowest number goes first."""

    CRITICAL = 0  # Lie Detector, death, disconnect
    RECOVERY = 1
    GAMEPLAY = 2


@dataclass(frozen=True, slots=True)
class Intent:
    """Something the bot thread should see to. ``name`` says which handler; ``detail`` is for that handler."""

    name: str
    lane: Lane
    detail: object = None  # immutable: it crosses threads


class IntentLanes:
    """The three queues, and the abort token of what the bot thread is running.

    The token is fired from the moment a CRITICAL intent is handed in until the bot thread takes
    one, and for good after ``close``.
    """

    def __init__(self, capacity: int = LANE_CAPACITY) -> None:
        self._capacity = capacity
        self._lock = threading.Lock()
        self._queues: dict[Lane, deque[Intent]] = {lane: deque() for lane in Lane}
        self._closing = AbortToken()
        self._abort = self._closing.child()

    @property
    def abort(self) -> AbortToken:
        """What the bot thread passes to every step and every wait."""
        return self._abort

    @property
    def closing(self) -> AbortToken:
        """Fires only when the lanes are closed: for a wait that a CRITICAL intent should not end."""
        return self._closing

    @property
    def closed(self) -> bool:
        """True once ``close`` was called."""
        return self._closing.fired

    # --- any thread -----------------------------------------------------------------------

    def submit(self, intent: Intent) -> bool:
        """Hand an intent in. False when its lane is full or the agent is stopping. Never waits for the bot thread."""
        with self._lock:
            if self.closed:
                return False
            queue = self._queues[intent.lane]
            if len(queue) >= self._capacity:
                return False  # a full CRITICAL lane has fired the token already
            queue.append(intent)
            if intent.lane is Lane.CRITICAL:
                self._queues[Lane.GAMEPLAY].clear()
                self._abort.fire(f"critical: {intent.name}")
        return True

    def close(self) -> None:
        """End it: the running step is aborted, nothing more is taken or given out."""
        with self._lock:
            self._closing.fire("the agent is stopping")
            for queue in self._queues.values():
                queue.clear()

    # --- the bot thread -------------------------------------------------------------------

    def take(self, down_to: Lane) -> Intent | None:
        """The next intent of the lanes from CRITICAL down to ``down_to``, or None.

        Taking a CRITICAL one makes the token new for the step that answers it, and drops the
        GAMEPLAY intents that came in since it was handed in: they were planned without knowing of it.
        """
        with self._lock:
            if self.closed:
                return None
            for lane in Lane:
                if lane <= down_to and self._queues[lane]:
                    return self._taken(lane)
        return None

    def _taken(self, lane: Lane) -> Intent:
        if lane is Lane.CRITICAL:
            self._queues[Lane.GAMEPLAY].clear()
            self._abort.reset()
        return self._queues[lane].popleft()
