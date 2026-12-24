"""What the local API reads of a running agent (``ApiSources``), besides the control surface.

Everything here is called on the API's threads. It reads references that are replaced whole and
never changed, so it holds up neither the bot thread nor the capture.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from maple_vision.capture.service import NO_BACKEND, CaptureService
from maple_vision.frames import FrameBuffer, Image
from maple_vision.minimap.tracker import MinimapTracker

from .api import Metric
from .runtime import AgentInput, BotLoop
from .runtime.status import capture_info
from .runtime.world import is_calibrated


class NewestPictures:
    """The newest frame and the newest minimap. None once there is no game window: an old picture would mislead."""

    def __init__(self, frames: FrameBuffer, tracker: MinimapTracker, capture: CaptureService) -> None:
        self._frames = frames
        self._tracker = tracker
        self._capture = capture

    def screenshot(self) -> Image | None:
        """The game's client area."""
        frame = self._frames.latest()
        if frame is None or self._capture.backend_name == NO_BACKEND:
            return None
        return frame.image

    def minimap(self) -> Image | None:
        """The minimap's part of the newest frame, when it is known to be the minimap."""
        output = self._tracker.outputs.latest()
        if output is None or not is_calibrated(output.calibration) or self._capture.backend_name == NO_BACKEND:
            return None
        return output.picture


def agent_metrics(
    capture: CaptureService, tracker: MinimapTracker, bot: BotLoop, agent_input: AgentInput
) -> Callable[[], Iterable[Metric]]:
    """The agent's measurements, for ``/v1/metrics``."""

    def read() -> Iterable[Metric]:
        seen, turns = capture_info(capture, tracker, ready=False), bot.times.figures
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
            Metric("maple_input_refused_total", "Input refused", agent_input.refusals(), kind="counter"),
        )

    return read
