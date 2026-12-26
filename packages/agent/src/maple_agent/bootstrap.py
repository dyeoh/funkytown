"""Building the agent, starting it and ending it (ADR-0002).

``build_context`` makes every part and gives each what it needs through its constructor. It starts
nothing. ``Agent`` owns the context: it alone starts and stops the threads.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import cv2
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
from maple_vision.capture.client_dialog import Desktop
from maple_vision.capture.service import CaptureService
from maple_vision.capture.window import make_dpi_aware
from maple_vision.frames import FrameBuffer
from maple_vision.minimap.calibration import MinimapCalibrator
from maple_vision.minimap.player import PlayerMatcher
from maple_vision.minimap.tracker import MinimapTracker

from .api import ApiSources, DebugFiles, LocalApi, read_version
from .control import CommandRegistry, ControlOptions, ControlSurface
from .control.surface import utc_now
from .folders import ASSETS, DataFolder, installation
from .legacy_settings import LegacySettings
from .runtime import (
    Act,
    AgentInput,
    BotLoop,
    BotParts,
    IntentLanes,
    StateKeeper,
    StopRequest,
    Telling,
    TrackerFeed,
    WorldModel,
    new_state_machine,
    open_agent_input,
)
from .runtime.commands import BotCommands
from .runtime.inputs import open_interception
from .runtime.status import StatusReport
from .settings import AgentSettings
from .sources import NewestPictures, SessionFrame, agent_metrics
from .watch import Kit, SightingAnswers, Views, Watchers, watcher_plans
from .watch.kit import open_desktop

log = get_logger(__name__)

PLAYER_MARKER = "detection.minimap.player"  # the game's own sprite, in the asset manifest
STOP_WITHIN_S = 15.0  # for everything: each step gets what is left of it, the API 5 s at most
BOT_WITHIN_S = 4.0
WATCHERS_WITHIN_S = 2.0  # a look takes some 0.1 s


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


def limit_image_threads(count: int | None) -> int:
    """Give OpenCV at most ``count`` threads, in the whole process; None changes nothing. Returns how many it has."""
    if count is not None:
        cv2.setNumThreads(count)
    return cv2.getNumThreads()


@dataclass(frozen=True, slots=True)
class Outside:
    """Where the agent meets the machine. Tests put their own in."""

    prepare: Callable[[], None] = prepare_process
    open_capture: Callable[[str], CaptureBackend | None] = open_game_capture
    open_input: Callable[[], InputBackend] = open_interception  # called only when the agent is not watch-only
    open_desktop: Callable[[], Desktop | None] = open_desktop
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
    newest: SessionFrame
    capture: CaptureService
    tracker: MinimapTracker
    world: WorldModel  # the bot thread's; others read ``world.seen`` only
    status: StatusReport
    input: AgentInput
    lanes: IntentLanes
    control: ControlSurface
    bot: BotLoop
    watchers: Watchers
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
    newest: SessionFrame
    capture: CaptureService
    tracker: MinimapTracker
    views: Views  # for the watchers: the newest frame with what the tracker made of it


def build_vision(settings: AgentSettings, feed: TrackerFeed, bus: EventBus, root: Path, outside: Outside) -> Vision:
    """The capture service with the minimap tracker on it. Raises when the marker's sprite is not the pinned one."""
    sprite = AssetRegistry.from_dir(root / ASSETS).load(PLAYER_MARKER)
    # No store for the boxes: they are kept by map, and nothing tells the agent the map yet.
    tracker = MinimapTracker(
        MinimapCalibrator(clock=outside.clock), PlayerMatcher(sprite), lambda: feed.context, clock=outside.clock
    )
    frames, newest, title = FrameBuffer(), SessionFrame(), settings.capture.window_title
    views = Views(tracker, outside.utc_now, outside.clock)
    capture = CaptureService(
        lambda: outside.open_capture(title),
        frames,
        bus=bus,
        clock=outside.clock,
        trackers=[newest, tracker, views],  # in this order: the last asks the one before it
    )
    return Vision(frames, newest, capture, tracker, views)


def build_watchers(
    settings: AgentSettings, vision: Vision, lanes: IntentLanes, answers: SightingAnswers, root: Path, outside: Outside
) -> Watchers:
    """The watchers that are switched on. Their pictures and models are not read here but on their own thread."""
    plans = [plan for plan in watcher_plans() if settings.watchers.looks(plan.name)]
    kit = Kit(root / ASSETS, outside.clock, outside.open_desktop)
    return Watchers(plans, kit, vision.views, lanes, answers.answered, outside.clock)


def build_context(given: Given, outside: Outside | None = None, acts: Mapping[str, Act] | None = None) -> AppContext:
    """Every part of the agent, wired and not started. ``acts`` says who else answers which intent.

    It cannot name a watcher's: only ``SightingAnswers`` notes what it has answered, and without that note
    a watcher would hand the same sighting in for ever.

    Raises when the installation is incomplete, or when the agent is not watch-only and the input
    driver cannot be used. Nothing needs undoing then.
    """
    outside, acts = outside or Outside(), acts or {}
    settings, clock = given.settings, outside.clock
    root = outside.installation()
    version = read_version(root, outside.utc_now())
    bus, lanes, stop, feed = EventBus(clock), IntentLanes(), StopRequest(), TrackerFeed()
    fsm = new_state_machine(clock)
    vision = build_vision(settings, feed, bus, root, outside)
    agent_input = open_agent_input(watch_only=settings.watch_only, open_backend=outside.open_input, clock=clock)
    world, state = WorldModel(vision.capture, vision.tracker, clock), StateKeeper(fsm, lanes, feed)
    registry = CommandRegistry([BotCommands(state, world, stop).handler()])
    control = ControlSurface(registry, bus, ControlOptions(clock=clock, utc_now=outside.utc_now))
    answers = SightingAnswers([plan.name for plan in watcher_plans()], bus, outside.utc_now, clock)
    taken = answers.acts().keys() & acts.keys()
    if taken:
        raise ValueError(f"the watchers' intents have their answers: {sorted(taken)}")
    watchers = build_watchers(settings, vision, lanes, answers, root, outside)
    status = StatusReport(fsm, world, agent_input.info(), version, outside.utc_now, watchers)
    telling = Telling(status, world, control, bus, clock, outside.utc_now)
    fsm.on_change(telling.state_changed)
    bot = BotLoop(BotParts(state, world, telling, lanes, control, agent_input, stop, clock, {**answers.acts(), **acts}))
    sources = ApiSources(
        control=control,
        version=version,
        logs=given.logs,
        frames=NewestPictures(vision.newest, vision.tracker, vision.capture),
        files=DebugFiles({"debug": given.folder.debug}),
        metrics=agent_metrics(world, vision.capture, bot, agent_input, watchers),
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
        newest=vision.newest,
        capture=vision.capture,
        tracker=vision.tracker,
        world=world,
        status=status,
        input=agent_input,
        lanes=lanes,
        control=control,
        bot=bot,
        watchers=watchers,
        api=LocalApi(settings.api, secrets, sources, clock=clock),
        secrets=secrets,
        logs=given.logs,
        stop=stop,
    )


class AgentStoppedError(MapleError):
    """The agent was stopped before or while it started. It cannot be started again."""


class AgentStartedError(MapleError):
    """The agent was started before. It goes on as it is."""


class Agent:
    """The owner of a context: it starts the threads, and ends them in the opposite order of need.

    Started once: capture, bot thread, watchers, API. Stopped once, however far the start had come: the bot
    thread first, then the input, so that no key stays down whatever that thread does, then the
    control surface, so that the event streams still carry its last events, then the watchers, the API and
    the capture. A step of the stop that fails does not keep the next ones from running.
    """

    def __init__(self, context: AppContext) -> None:
        self.context = context
        self._turn = threading.Lock()  # starting and stopping take turns
        self._stopping = threading.Event()
        self._started = False
        self._clean: bool | None = None  # how the stop went; None before it

    def start(self) -> None:
        """Start everything. When it cannot, or a stop came first (``AgentStoppedError``), nothing is left running.

        On an agent that was started already it raises ``AgentStartedError`` and changes nothing.
        """
        try:
            self._begin()
        except AgentStartedError:
            raise
        except BaseException as exc:
            if not isinstance(exc, AgentStoppedError):
                self.context.stop.ask("start_failed", failed=True)
            self.stop()
            raise

    def _begin(self) -> None:
        parts = self.context
        with self._turn:
            if self._started:
                raise AgentStartedError("the agent was started already")
            for begin in (parts.capture.start, parts.bot.start, parts.watchers.start, parts.api.start):
                if self._stopping.is_set():
                    raise AgentStoppedError("the agent was stopped before it had started")
                begin()
            self._started = True

    def stop(self) -> bool:
        """End everything, within ``STOP_WITHIN_S``. From any thread but the agent's own, as often as one likes.

        True when every step went well and no thread of the agent is left.
        """
        self._stopping.set()
        with self._turn:
            if self._clean is None:
                self._clean = self._end()
            return self._clean

    def _end(self) -> bool:
        parts = self.context
        deadline = Deadline.after(STOP_WITHIN_S, SYSTEM_CLOCK)  # real time: it is real threads that are waited for
        bot = _step("bot", lambda: parts.bot.stop(BOT_WITHIN_S))
        let_go = _step("input", parts.input.disarm_and_let_go)
        control = _step("control", parts.control.close)
        watchers = _step("watchers", lambda: parts.watchers.stop(min(WATCHERS_WITHIN_S, deadline.remaining())))
        api = _step("api", lambda: parts.api.close(deadline.remaining()))
        capture = _step("capture", lambda: parts.capture.stop(deadline.remaining()))
        clean = all((bot, let_go, control, watchers, api, capture))
        reason = parts.stop.reason or "asked"
        if clean:
            log.info("agent.stopped", reason=reason)
        else:
            log.warning(
                "agent.stopped_badly",
                reason=reason,
                bot_ended=bot,
                input_let_go=let_go,
                control_ended=control,
                watchers_ended=watchers,
                api_ended=api,
                capture_ended=capture,
            )
        return clean


def _step(name: str, end: Callable[[], bool | None]) -> bool:
    """Run one step of the stop; False when it says so or fails. Nothing it raises reaches the next step."""
    try:
        return end() is not False
    except Exception:
        log.exception("agent.stop_step_failed", step=name)
        return False
