"""When the agent has to go so that the legacy bot does not suffer. The legacy bot earns; the agent is the guest.

The legacy bot reports its capture rate as the mean of a finished minute, so a slowdown shows a
minute later at best. Over 20 long legacy sessions of December 2026, without any agent, one minute in
a hundred lay under 80% of the usual rate (a swap, a restart, a change of map): one such minute in
an hour of 19 in a hundred, two in a row, or one under 60%, in an hour of 11 in a hundred.
"""

from __future__ import annotations

from dataclasses import dataclass

from maple_core.timing import Clock

from .legacy import LegacyCapture, LegacyStatus

SAME_FIGURES_S = 75.0  # two finished minutes can have the same figures: after so long it is another


@dataclass(frozen=True, slots=True)
class Floors:
    """The limits. Proposed to the owner with the check."""

    healthy_rate: float = 20.0  # images a second: under it the check does not begin
    low_share: float = 0.8  # of the baseline, for two finished minutes in a row
    very_low_share: float = 0.6  # for one
    free_mb_to_start: int = 1500
    free_mb: int = 1000  # for ``free_for_s``
    free_for_s: float = 15.0
    free_mb_at_once: int = 500
    legacy_silent_s: float = 60.0  # its status page does not answer
    agent_silent_s: float = 45.0  # the agent's API does not
    loading_s: float = 90.0  # after the agent's start its watchers may still be loading
    watchers_off_s: float = 30.0


class Windows:
    """Tells one finished minute of the legacy capture from the next, by its figures."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._last: LegacyCapture | None = None
        self._since = clock.now()

    def new_rate(self, capture: LegacyCapture) -> float | None:
        """The rate of a minute that was not seen before; None for one that was, and for the first of all."""
        now, first = self._clock.now(), self._last is None
        if not first and capture == self._last and now - self._since < SAME_FIGURES_S:
            return None
        self._last, self._since = capture, now
        return None if first else capture.images_per_s


class Lasting:
    """How long something has been so without a break."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._since: float | None = None

    def for_s(self, *, true: bool) -> float:
        """Seconds since it became true; 0 when it is not, or only just."""
        now = self._clock.now()
        if not true:
            self._since = None
            return 0.0
        if self._since is None:
            self._since = now
        return now - self._since


class Guard:
    """Judges each look at the legacy bot, the machine and the agent. Each call gives the reason to stop, or nothing."""

    def __init__(self, baseline: float, clock: Clock, floors: Floors | None = None) -> None:
        self.baseline = baseline
        self.floors = floors or Floors()
        self._clock = clock
        self._began = clock.now()
        self._windows = Windows(clock)
        self._low_before = False  # the minute before this one was low
        self._silent, self._short, self._agent_silent, self._off = (Lasting(clock) for _ in range(4))
        self.rates: list[float] = []  # of each finished minute since the guard began

    def legacy(self, status: LegacyStatus | None) -> str:
        """The legacy bot; None when its page did not answer."""
        silent_s = self._silent.for_s(true=status is None)
        if silent_s >= self.floors.legacy_silent_s:
            return f"the legacy bot's status page has not answered for {silent_s:.0f} s"
        rate = None if status is None else self._windows.new_rate(status.capture)
        return "" if rate is None else self._judge_rate(rate)

    def _judge_rate(self, rate: float) -> str:
        self.rates.append(rate)
        share = rate / self.baseline
        low, low_before = share < self.floors.low_share, self._low_before
        self._low_before = low
        said = f"the legacy bot's capture fell to {rate:.1f} images a second, {share:.0%} of its {self.baseline:.1f}"
        if share < self.floors.very_low_share:
            return said
        return f"{said}, for the second minute in a row" if low and low_before else ""

    def machine(self, free_mb: int | None) -> str:
        """The machine's free memory; None when it cannot be read."""
        if free_mb is None:
            return ""
        short_s = self._short.for_s(true=free_mb < self.floors.free_mb)
        if free_mb < self.floors.free_mb_at_once or short_s >= self.floors.free_for_s:
            return f"the machine has only {free_mb} MB of memory free"
        return ""

    def agent(self, watchers_off: tuple[str, ...] | None) -> str:
        """The agent's watchers that cannot look; None when its API did not answer."""
        silent_s = self._agent_silent.for_s(true=watchers_off is None)
        if silent_s >= self.floors.agent_silent_s:
            return f"the agent's API has not answered for {silent_s:.0f} s"
        loaded = self._clock.now() - self._began >= self.floors.loading_s
        if (
            watchers_off is not None
            and self._off.for_s(true=loaded and bool(watchers_off)) >= self.floors.watchers_off_s
        ):
            return f"the agent's watchers cannot look: {', '.join(watchers_off)}"
        return ""
