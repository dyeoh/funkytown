"""What a running step has of the bot thread: its token, and the duty to let the agent live meanwhile."""

from __future__ import annotations

from collections.abc import Callable

from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, Deadline, sleep

from .lanes import Intent, Lane

TICK_EVERY_S = 0.1  # the longest a step may go without a ``tick``


class StepContext:
    """Given to the step that answers an intent.

    While a step runs the bot loop does not turn. So the step calls ``tick`` at least every
    ``TICK_EVERY_S``: it publishes the status when that is due and lets the commands through that
    may end the step. A step waits with ``sleep``, which does this by itself, and passes ``abort`` to
    every other wait. ``tick`` and ``sleep`` raise ``AbortedError`` when the step must end; the step
    lets it through and leaves within a moment.
    """

    def __init__(
        self, lane: Lane, abort: AbortToken, serve: Callable[[StepContext], None], clock: Clock = SYSTEM_CLOCK
    ) -> None:
        self.lane = lane
        self.abort = abort
        self._serve = serve
        self._clock = clock

    def tick(self) -> None:
        """Let the agent live for a moment. Costs microseconds when nothing is due."""
        self.abort.check()
        self._serve(self)
        self.abort.check()

    def sleep(self, seconds: float) -> None:
        """Wait, with a ``tick`` as often as one is needed."""
        deadline = Deadline.after(seconds, self._clock)
        while True:
            self.tick()
            left = deadline.remaining()
            if left <= 0:
                return
            sleep(min(left, TICK_EVERY_S), self.abort, self._clock)


Act = Callable[[Intent, StepContext], None]
"""Answers one intent, on the bot thread, as ``StepContext`` asks of it."""
