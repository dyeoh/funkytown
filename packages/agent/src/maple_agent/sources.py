"""What the local API reads of a running agent (``ApiSources``), besides the control surface.

Everything here is called on the API's threads. It reads references that are replaced whole and
never changed, so it holds up neither the bot thread nor the capture.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

import cv2
from maple_vision.capture.service import NO_BACKEND, CaptureService
from maple_vision.frames import Frame, Image
from maple_vision.minimap.tracker import MinimapTracker

from .api import Metric
from .runtime import AgentInput, BotLoop, WorldModel
from .runtime.status import capture_info
from .runtime.world import is_calibrated
from .watch import Watchers


class SessionFrame:
    """The newest frame together with the capture session it came from (a ``FrameTracker``).

    The capture service never empties its ``FrameBuffer``: after the game was closed and opened again
    the buffer still holds the old game's last frame until a new one comes, and nothing there tells.
    """

    def __init__(self) -> None:
        self._held: tuple[Frame, int] | None = None

    def on_frame(self, frame: Frame, session: int) -> None:
        """On the capture worker: a frame was published."""
        self._held = (frame, session)

    def on_idle(self, *, capturing: bool) -> None:
        """On the capture worker: no frame came. Without a client area the last one is over."""
        if not capturing:
            self._held = None

    def of(self, session: int) -> Frame | None:
        """The newest frame, if it is from ``session``."""
        held = self._held
        return held[0] if held is not None and held[1] == session else None


class NewestPictures:
    """The newest frame and the newest minimap of the running capture session, and never of one before it."""

    def __init__(self, newest: SessionFrame, tracker: MinimapTracker, capture: CaptureService) -> None:
        self._newest = newest
        self._tracker = tracker
        self._capture = capture

    def screenshot(self) -> Image | None:
        """The game's client area."""
        if self._capture.backend_name == NO_BACKEND:
            return None
        frame = self._newest.of(self._capture.sessions)
        return None if frame is None else frame.image

    def minimap(self) -> Image | None:
        """The minimap's part of the newest frame, when it is known to be the minimap."""
        if self._capture.backend_name == NO_BACKEND:
            return None
        output = self._tracker.outputs.latest()
        calibration = None if output is None else output.calibration
        if output is None or calibration is None or not is_calibrated(calibration):
            return None
        return output.picture if calibration.session == self._capture.sessions else None


def agent_metrics(
    world: WorldModel, capture: CaptureService, bot: BotLoop, agent_input: AgentInput, watchers: Watchers
) -> Callable[[], Iterable[Metric]]:
    """The agent's measurements, for ``/v1/metrics``."""

    def read() -> Iterable[Metric]:
        seen, turns = capture_info(world.seen), bot.times.figures
        return (
            Metric("maple_capture_images_per_s", "Frames published in the last window", seen.fps),
            Metric("maple_capture_age_p50_ms", "Age of a frame when it is published, median", seen.p50_latency_ms),
            Metric("maple_capture_age_p95_ms", "Age of a frame when it is published, p95", seen.p95_latency_ms),
            Metric("maple_capture_positions_per_s", "Player positions found in the last window", seen.positions_per_s),
            Metric("maple_capture_unwritten", "Images dropped as unwritten in the last window", seen.unwritten),
            Metric("maple_capture_overrun", "Images replaced before they were taken in the last window", seen.overrun),
            Metric("maple_capture_sessions_total", "Capture sessions started", capture.sessions, kind="counter"),
            Metric("maple_bot_turns_per_s", "Turns of the bot loop", turns.turns_per_s),
            Metric("maple_bot_turn_p50_ms", "Time of a turn without its wait, median", turns.p50_ms),
            Metric("maple_bot_turn_p95_ms", "Time of a turn without its wait, p95", turns.p95_ms),
            Metric("maple_bot_turn_longest_ms", "The longest turn of the last window", turns.longest_ms),
            Metric("maple_image_threads", "Threads OpenCV may use for one picture", float(cv2.getNumThreads())),
            Metric("maple_input_refused_total", "Input refused", agent_input.refusals.count, kind="counter"),
            *watcher_metrics(watchers),
        )

    return read


def watcher_metrics(watchers: Watchers) -> Iterable[Metric]:
    """What the watchers cost and when each last looked. A figure nobody has yet is left out."""
    passes, now_idle = watchers.pass_figures, watchers.idle_s()
    yield Metric("maple_watch_pass_p50_ms", "Time of a pass in which a watcher looked, median", passes.p50_ms)
    yield Metric("maple_watch_pass_p95_ms", "Time of a pass in which a watcher looked, p95", passes.p95_ms)
    yield Metric("maple_watch_pass_longest_ms", "The longest pass of the last window", passes.longest_ms)
    if now_idle is not None:
        yield Metric("maple_watch_idle_s", "Seconds since any watcher last looked", now_idle)
    for facts in watchers.facts:
        label = (("watcher", facts.name),)
        yield Metric("maple_watcher_on", "1 when the watcher looks, 0 when it cannot", float(facts.on), label)
        if facts.looked_at is not None:
            idle_s = watchers.since(facts.looked_at)
            yield Metric("maple_watcher_idle_s", "Seconds since the watcher last looked", idle_s, label)
        figures = facts.figures
        yield Metric("maple_watcher_looks_per_s", "Looks in the last window", figures.turns_per_s, label)
        yield Metric("maple_watcher_look_p50_ms", "Time of a look, median", figures.p50_ms, label)
        yield Metric("maple_watcher_look_p95_ms", "Time of a look, p95", figures.p95_ms, label)
        yield Metric("maple_watcher_look_longest_ms", "The longest look of the last window", figures.longest_ms, label)
        gaps = facts.gaps
        yield Metric("maple_watcher_gap_p50_ms", "Time from one look to the next, median", gaps.p50_ms, label)
        yield Metric("maple_watcher_gap_p95_ms", "Time from one look to the next, p95", gaps.p95_ms, label)
        yield Metric("maple_watcher_gap_longest_ms", "The longest time between two looks", gaps.longest_ms, label)
