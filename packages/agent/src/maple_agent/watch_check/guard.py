"""When the agent has to go so that the legacy bot does not suffer. The legacy bot earns; the agent is the guest.

The legacy bot reports its capture rate as the mean of a finished minute and nothing that says which
minute it was, so a slowdown shows one to three minutes late. What protects the bot until then is the
agent's lower priority. Over 14 long legacy sessions of December 2026, without any agent, one minute in
a hundred lay under 80% of the usual rate (a swap, a restart, a change of map): one such minute in
an hour of 19 in a hundred, two in a row, or one under 60%, in an hour of 11 in a hundred.
"""

from __future__ import annotations

from dataclasses import dataclass

from maple_core.timing import Clock

from .legacy import LegacyCapture, LegacyStatus


@dataclass(frozen=True, slots=True)
class Floors:
    """The limits. Proposed to the owner with the check."""

    healthy_rate: float = 20.0  # images a second: under it the check does not begin
    low_share: float = 0.8  # of the baseline, for two finished minutes in a row
    very_low_share: float = 0.6  # for one
    unreported_s: float = 180.0  # the same figures for so long: the bot has stopped reporting its capture
    free_mb_to_start: int = 1500
    free_mb: int = 1000  # for ``free_for_s``
    free_for_s: float = 15.0
    free_mb_at_once: int = 500
    legacy_silent_s: float = 60.0  # its status page does not answer
    agent_silent_s: float = 45.0  # the agent's API does not
    loading_s: float = 90.0  # after the agent's start its watchers may still be loading
    watchers_off_s: float = 30.0


class Windows:
    """Tells one finished minute of the legacy capture from the next, by its figures alone.

    The status has no counter and no time of the minute. So the same figures are the same minute, however
    long they stay: two minutes that happen to be alike count as one, and one minute never as two.
    """

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._last: LegacyCapture | None = None
        self._since = clock.now()

    def new_rate(self, capture: LegacyCapture) -> float | None:
        """The rate of a minute that was not seen before; None for one that was, and for the first of all."""
        if capture == self._last:
            return None
        first, self._last, self._since = self._last is None, capture, self._clock.now()
        return None if first else capture.images_per_s

    @property
    def unchanged_s(self) -> float:
        """How long the figures have been the same."""
        return self._clock.now() - self._since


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
        if baseline <= 0:
            raise ValueError("a baseline is more than nothing")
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
        if status is None:
            return ""
        rate = self._windows.new_rate(status.capture)
        if rate is not None:
            return self._judge_rate(rate, status)
        unchanged_s = self._windows.unchanged_s
        if unchanged_s >= self.floors.unreported_s:
            state = said_state(status)
            return f"the legacy bot ({state}) has not reported its capture for {unchanged_s:.0f} s"
        return ""

    def _judge_rate(self, rate: float, status: LegacyStatus) -> str:
        self.rates.append(rate)
        share = rate / self.baseline
        low, low_before = share < self.floors.low_share, self._low_before
        self._low_before = low
        said = (
            f"the legacy bot's capture fell to {rate:.1f} images a second, {share:.0%} of its {self.baseline:.1f}, "
            f"while it was {said_state(status)}"
        )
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
        """The agent's watchers that cannot look; None when its API did not answer.

        A silence says nothing of the watchers, so the time they have been off begins anew after it.
        """
        silent_s = self._agent_silent.for_s(true=watchers_off is None)
        if silent_s >= self.floors.agent_silent_s:
            return f"the agent's API has not answered for {silent_s:.0f} s"
        loaded = self._clock.now() - self._began >= self.floors.loading_s
        off_s = self._off.for_s(true=loaded and bool(watchers_off))
        if watchers_off and off_s >= self.floors.watchers_off_s:
            return f"the agent's watchers cannot look: {', '.join(watchers_off)}"
        return ""


def said_state(status: LegacyStatus) -> str:
    """The bot's state as it may be repeated: one plain word."""
    return status.state if status.state.isalpha() else "in an unknown state"
