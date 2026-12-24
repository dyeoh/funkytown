"""Building the agent, starting it and ending it (ADR-0002).

``build_context`` makes every part and gives each what it needs through its constructor. It starts
nothing. ``Agent`` owns the context: it alone starts and stops the threads.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from maple_contracts.api.v1 import BotState
from maple_contracts.common import VersionInfo
from maple_core.bus import EventBus
from maple_core.errors import MapleError
from maple_core.fsm import StateMachine
from maple_core.logging import RingBufferHandler, get_logger
from maple_core.secrets import SecretResolver, default_resolver
from maple_core.timing import SYSTEM_CLOCK, Clock, Deadline
from maple_input.backend import InputBackend
from maple_vision.assets.registry import AssetRegistry
from maple_vision.capture.backend import CaptureBackend
from maple_vision.capture.service import CaptureService
from maple_vision.capture.window import make_dpi_aware
from maple_vision.frames import FrameBuffer
from maple_vision.minimap.calibration import MinimapCalibrator
from maple_vision.minimap.player import PlayerMatcher
from maple_vision.minimap.tracker import MinimapTracker, TrackContext

from .api import ApiSources, DebugFiles, LocalApi, read_version
from .control import CommandRegistry, ControlOptions, ControlSurface
from .control.surface import utc_now
from .folders import ASSETS, DataFolder, installation
from .legacy_settings import LegacySettings
from .runtime import (
    AgentInput,
    BotLoop,
    BotParts,
    IntentLanes,
    StopRequest,
    WorldModel,
    new_state_machine,
    open_agent_input,
)
from .runtime.commands import BotCommands
from .runtime.inputs import open_interception
from .runtime.states import game_phase
from .runtime.status import StatusReport
from .settings import AgentSettings
from .sources import NewestPictures, agent_metrics

log = get_logger(__name__)

PLAYER_MARKER = "detection.minimap.player"  # the game's own sprite, in the asset manifest
STOP_WITHIN_S = 15.0  # for everything: the bot thread, the API (5 s of its own) and the capture (5 s of its own)
BOT_WITHIN_S = 4.0


def open_game_capture(title: str) -> CaptureBackend | None:
    """A capture of the game window, or None while there is none. The backend is loaded here: it needs Windows."""
    if sys.platform != "win32":
        return None
    from maple_vision.capture.wgc import open_game_window

    return open_game_window(title)


def prepare_process() -> None:
    """Have Windows give this process real pixels. Once, before anything looks at a window."""
    if sys.platform == "win32":
        make_dpi_aware()


@dataclass(frozen=True, slots=True)
class Outside:
    """Where the agent meets the machine. Tests put their own in."""

    prepare: Callable[[], None] = prepare_process
    open_capture: Callable[[str], CaptureBackend | None] = open_game_capture
    open_input: Callable[[], InputBackend] = open_interception  # called only when the agent is not watch-only
    secrets: Callable[[Path], SecretResolver] = default_resolver
    installation: Callable[[], Path] = installation
    clock: Clock = SYSTEM_CLOCK
    utc_now: Callable[[], datetime] = utc_now


@dataclass(frozen=True, slots=True)
class AppContext:
    """Every part of one agent. Nothing is reached in any other way."""

    settings: AgentSettings
    legacy: LegacySettings | None  # what a legacy bot on this machine is set to, when the agent was pointed at one
    folder: DataFolder
    version: VersionInfo
    clock: Clock
    bus: EventBus
    fsm: StateMachine[BotState]
    frames: FrameBuffer
    capture: CaptureService
    tracker: MinimapTracker
    input: AgentInput
    lanes: IntentLanes
    control: ControlSurface
    bot: BotLoop
    api: LocalApi
    secrets: SecretResolver
    logs: RingBufferHandler
    stop: StopRequest


@dataclass(frozen=True, slots=True)
class Given:
    """What the program found out before it builds the agent."""

    settings: AgentSettings
    folder: DataFolder
    logs: RingBufferHandler
    legacy: LegacySettings | None = None


@dataclass(frozen=True, slots=True)
class Vision:
    """The capture and what runs on it."""

    frames: FrameBuffer
    capture: CaptureService
    tracker: MinimapTracker


def build_vision(
    settings: AgentSettings, fsm: StateMachine[BotState], bus: EventBus, root: Path, outside: Outside
) -> Vision:
    """The capture service with the minimap tracker on it. Raises when the marker's sprite is not the pinned one."""
    sprite = AssetRegistry.from_dir(root / ASSETS).load(PLAYER_MARKER)
    # No store for the boxes: they are kept by map, and nothing tells the agent the map yet.
    tracker = MinimapTracker(
        MinimapCalibrator(clock=outside.clock),
        PlayerMatcher(sprite),
        lambda: TrackContext(game_phase(fsm.state), None),
        clock=outside.clock,
    )
    frames, title = FrameBuffer(), settings.capture.window_title
    capture = CaptureService(
        lambda: outside.open_capture(title), frames, bus=bus, clock=outside.clock, trackers=[tracker]
    )
    return Vision(frames, capture, tracker)


def build_context(given: Given, outside: Outside | None = None) -> AppContext:
    """Every part of the agent, wired and not started.

    Raises when the installation is incomplete, or when the agent is not watch-only and the input
    driver cannot be used. Nothing needs undoing then.
    """
    outside = outside or Outside()
    settings, clock = given.settings, outside.clock
    root = outside.installation()
    version = read_version(root, outside.utc_now())
    bus, fsm, lanes, stop = EventBus(clock), new_state_machine(clock), IntentLanes(), StopRequest()
    vision = build_vision(settings, fsm, bus, root, outside)
    agent_input = open_agent_input(watch_only=settings.watch_only, open_backend=outside.open_input, clock=clock)
    registry = CommandRegistry([BotCommands(fsm, stop).handler()])
    control = ControlSurface(registry, bus, ControlOptions(clock=clock, utc_now=outside.utc_now))
    world = WorldModel(vision.capture, vision.tracker, clock)
    seen, fixed = (vision.capture, vision.tracker), (agent_input.info(), version)
    status = StatusReport(fsm, world, seen, fixed, outside.utc_now)
    bot = BotLoop(BotParts(fsm, world, status, lanes, control, agent_input, bus, clock, outside.utc_now))
    sources = ApiSources(
        control=control,
        version=version,
        logs=given.logs,
        frames=NewestPictures(vision.frames, vision.tracker, vision.capture),
        files=DebugFiles({"debug": given.folder.debug}),
        metrics=agent_metrics(vision.capture, vision.tracker, bot, agent_input),
    )
    secrets = outside.secrets(given.folder.root)
    return AppContext(
        settings=settings,
        legacy=given.legacy,
        folder=given.folder,
        version=version,
        clock=clock,
        bus=bus,
        fsm=fsm,
        frames=vision.frames,
        capture=vision.capture,
        tracker=vision.tracker,
        input=agent_input,
        lanes=lanes,
        control=control,
        bot=bot,
        api=LocalApi(settings.api, secrets, sources, clock=clock),
        secrets=secrets,
        logs=given.logs,
        stop=stop,
    )


class AgentStoppedError(MapleError):
    """The agent was stopped before or while it started. It cannot be started again."""


class Agent:
    """The owner of a context: it starts the threads, and ends them in the opposite order of need.

    Started once: capture, bot thread, API. Stopped once, however far the start had come: the bot
    thread first (it lets go of every key), then the control surface, so that the event streams still
    carry its last events, then the API, then the capture.
    """

    def __init__(self, context: AppContext) -> None:
        self.context = context
        self._turn = threading.Lock()  # starting and stopping take turns
        self._stopping = threading.Event()
        self._clean: bool | None = None  # how the stop went; None before it

    def start(self) -> None:
        """Start everything. When it cannot, or a stop came first (``AgentStoppedError``), nothing is left running."""
        try:
            self._begin()
        except BaseException:
            self.stop()
            raise

    def _begin(self) -> None:
        parts = self.context
        with self._turn:
            for begin in (parts.capture.start, parts.bot.start, parts.api.start):
                if self._stopping.is_set():
                    raise AgentStoppedError("the agent was stopped before it had started")
                begin()

    def stop(self) -> bool:
        """End everything, within ``STOP_WITHIN_S``. From any thread but the agent's own, as often as one likes.

        True when no thread of the bot or the API is left.
        """
        self._stopping.set()
        with self._turn:
            if self._clean is None:
                self._clean = self._end()
            return self._clean

    def _end(self) -> bool:
        parts = self.context
        deadline = Deadline.after(STOP_WITHIN_S, SYSTEM_CLOCK)  # real time: it is real threads that are waited for
        bot_ended = parts.bot.stop(deadline.sub(BOT_WITHIN_S))
        if not bot_ended:
            parts.input.guard.release_all()  # its thread hangs: the keys go up without it
        parts.control.close()
        api_ended = parts.api.close()
        parts.capture.stop()
        log.info("agent.stopped", bot_ended=bot_ended, api_ended=api_ended, reason=parts.stop.reason or "asked")
        return bot_ended and api_ended
