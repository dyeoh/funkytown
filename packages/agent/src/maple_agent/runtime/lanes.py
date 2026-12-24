"""What other threads want of the bot thread, in three priority lanes (ADR-0003).

A watcher or a solver hands in an ``Intent`` and goes on; the bot thread takes them one by one, the
most urgent lane first. A lane keeps one waiting intent for each name, the newest: a watcher that
sees the same thing on every frame may hand it in every time.

A CRITICAL intent does two things at once, on the thread that hands it in: it fires the token of
the running step, unless that step is CRITICAL itself, and it throws the queued GAMEPLAY intents
away. Letting go of the keys is the bot thread's own first act after that, because no other thread
sends input.
"""

from __future__ import annotations

import threading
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
    """The three queues, and the tokens that end what the bot thread is doing.

    No token is ever used twice. The ``alarm`` is fired as long as a CRITICAL intent waits; when the
    bot thread has taken the last of them there is a new one, and whoever still holds the old one
    sees it fired for good.
    """

    def __init__(self, capacity: int = LANE_CAPACITY) -> None:
        if capacity < 1:
            raise ValueError(f"a lane holds at least one intent, not {capacity}")
        self._capacity = capacity
        self._lock = threading.Lock()
        self._queues: dict[Lane, dict[str, Intent]] = {lane: {} for lane in Lane}  # by name, in order of arrival
        self._closing = AbortToken()
        self._alarm = self._closing.child()
        self._respite = self._closing.child()

    @property
    def alarm(self) -> AbortToken:
        """For whatever a CRITICAL intent should end: a wait between turns, a command."""
        with self._lock:
            return self._alarm

    @property
    def closing(self) -> AbortToken:
        """Fires only when the lanes are closed."""
        return self._closing

    @property
    def closed(self) -> bool:
        """True once ``close`` was called."""
        return self._closing.fired

    # --- any thread -----------------------------------------------------------------------

    def submit(self, intent: Intent) -> bool:
        """Hand an intent in, in the place of a waiting one of its name. Never waits for the bot thread.

        False when it was not kept: the agent is stopping, or its lane is full of other names. A
        CRITICAL intent ends the running step and flushes GAMEPLAY also when its lane is full.
        """
        with self._lock:
            if self.closed:
                return False
            queue = self._queues[intent.lane]
            kept = intent.name in queue or len(queue) < self._capacity
            if kept:
                queue[intent.name] = intent
            if intent.lane is Lane.CRITICAL:
                self._queues[Lane.GAMEPLAY].clear()
                self._alarm.fire(f"critical: {intent.name}")
                self._respite.fire(f"critical: {intent.name}")
        return kept

    def close(self) -> None:
        """End it: whatever is running is aborted, nothing more is taken or given out."""
        with self._lock:
            self._closing.fire("the agent is stopping")
            for queue in self._queues.values():
                queue.clear()

    # --- the bot thread -------------------------------------------------------------------

    def take(self, down_to: Lane) -> Intent | None:
        """The next intent of the lanes from CRITICAL down to ``down_to``, or None.

        With a CRITICAL one the GAMEPLAY intents go that came in since it was handed in: they were
        planned without knowing of it.
        """
        with self._lock:
            for lane in Lane:
                if lane <= down_to and self._queues[lane]:
                    return self._taken(lane)
        return None

    def step_token(self, lane: Lane) -> AbortToken:
        """A token for one step that answers an intent of ``lane``. Only a stop ends a CRITICAL one."""
        with self._lock:
            return (self._closing if lane is Lane.CRITICAL else self._alarm).child()

    def respite(self) -> AbortToken:
        """A token for one command that goes before a waiting CRITICAL intent. The next one handed in fires it."""
        with self._lock:
            self._respite = self._closing.child()
            return self._respite

    def flush(self) -> None:
        """Forget what waits in RECOVERY and GAMEPLAY."""
        with self._lock:
            self._queues[Lane.RECOVERY].clear()
            self._queues[Lane.GAMEPLAY].clear()

    def _taken(self, lane: Lane) -> Intent:
        queue = self._queues[lane]
        intent = queue.pop(next(iter(queue)))
        if lane is Lane.CRITICAL:
            self._queues[Lane.GAMEPLAY].clear()
            if not queue:
                self._alarm = self._closing.child()
        return intent
