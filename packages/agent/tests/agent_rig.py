"""An agent without a machine: a made screen, a fake or replayed capture, and an input that writes down."""

from __future__ import annotations

import http.client
import json
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from conftest import TOKEN, Store
from maple_agent.api import ApiSettings
from maple_agent.bootstrap import Agent, AppContext, Given, Outside, build_context, build_vision
from maple_agent.control import CommandRegistry, ControlOptions, ControlSurface
from maple_agent.folders import DataFolder, installation
from maple_agent.runtime import (
    Act,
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
from maple_agent.runtime.commands import BotCommands
from maple_agent.runtime.status import StatusReport
from maple_agent.settings import AgentSettings
from maple_agent.watch import Kit, SightingAnswers, Views, Watchers, watcher_plans
from maple_contracts.api.v1 import BotCommand, BotRequest, BotState, CommandEnvelope
from maple_contracts.common import VersionInfo
from maple_core.bus import EventBus
from maple_core.logging import RingBufferHandler
from maple_core.secrets import SecretResolver
from maple_core.timing import SYSTEM_CLOCK, Deadline, FakeClock, wait_until
from maple_input.backend import FakeBackend as FakeInput
from maple_vision.assets.registry import AssetRegistry
from maple_vision.capture.backend import CaptureBackend, ClientGeometry
from maple_vision.capture.backend import FakeBackend as FakeCapture
from maple_vision.capture.client_dialog import Desktop
from maple_vision.capture.replay import INDEX, FrameFolderWriter, ReplayBackend
from maple_vision.frames import Frame, Image

WAIT_S = 20.0  # bound on every wait: reached only when something hangs
NOW = datetime(2026, 12, 25, tzinfo=UTC)
CLIENT = (1366, 768)
MINIMAP = (9, 70)  # top-left of the picture inside the border drawn below
OWN_THREADS = ("bot", "api-", "capture-", "watchers")


def until(condition: Callable[[], bool]) -> None:
    wait_until(condition, Deadline.after(WAIT_S))


def screen(marker: tuple[int, int] | None = (120, 40)) -> Image:
    """A client image with a minimap, and the player's marker at ``marker`` on it (top-left, minimap pixels)."""
    image = np.full((CLIENT[1], CLIENT[0], 3), 40, np.uint8)
    cv2.rectangle(image, (7, 68), (250, 146), (230, 230, 230), 2)
    if marker is not None:
        sprite = AssetRegistry.from_dir(installation() / "assets").load("detection.minimap.player")
        height, width = sprite.shape[:2]
        x, y = MINIMAP[0] + marker[0], MINIMAP[1] + marker[1]
        patch = image[y : y + height, x : x + width]
        shown = sprite[..., 3] > 0
        patch[shown] = sprite[..., :3][shown]
    return image


def bgra(image: Image) -> Image:
    return cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)  # type: ignore[return-value]


def recording(folder: Path) -> Path:
    """Three frames of a walking player, and then the last one again, four times a second for a minute."""
    with FrameFolderWriter(folder) as writer:
        for number, x in enumerate((100, 110, 120), start=1):
            writer.add(Frame(screen((x, 40)), number, number * 0.05))
    index = folder / INDEX
    last = json.loads(index.read_text(encoding="utf-8").splitlines()[-1])
    again = (last | {"seq": 3 + n, "captured_at": 0.15 + n * 0.25} for n in range(1, 240))
    with index.open("a", encoding="utf-8", newline="\n") as file:
        file.writelines(json.dumps(line) + "\n" for line in again)
    return folder


def command(name: BotCommand, number: int = 1) -> CommandEnvelope:
    return CommandEnvelope(
        command_id=f"{name.value}{number}", idempotency_key=f"{name.value}{number}", command=BotRequest(command=name)
    )


@dataclass
class LoopRig:
    """The bot loop on a clock of its own. The test's thread is the bot thread, and the capture's too."""

    clock: FakeClock = field(default_factory=lambda: FakeClock(100.0))
    state: BotState = BotState.CLIENT_CLOSED
    acts: Mapping[str, Act] = field(default_factory=dict[str, Act])
    threaded: bool = False  # the loop is to run on its own thread, in real time

    def __post_init__(self) -> None:
        self.source: FakeCapture | None = None
        self.sent = FakeInput(self.clock)
        self.bus = EventBus()
        self.events = self.bus.subscribe_queue()
        self.lanes, self.stop, feed = IntentLanes(), StopRequest(), TrackerFeed(self.state)
        self.feed = feed
        self.fsm = new_state_machine(self.clock, self.state)
        outside = Outside(open_capture=lambda _title: self.source, clock=self.clock)
        self.vision = build_vision(AgentSettings(), feed, self.bus, installation(), outside)
        self.input = open_agent_input(watch_only=False, open_backend=lambda: self.sent)
        clock = SYSTEM_CLOCK if self.threaded else self.clock
        self.world = WorldModel(self.vision.capture, self.vision.tracker, clock)
        self.keeper = StateKeeper(self.fsm, self.lanes, feed)
        commands = BotCommands(self.keeper, self.world, self.stop)
        self.surface = ControlSurface(CommandRegistry([commands.handler()]), self.bus, ControlOptions(clock=clock))
        version = VersionInfo(package="maple-agent", version="2.0.0")
        plans = watcher_plans()
        self.answers = SightingAnswers([plan.name for plan in plans], self.bus, lambda: NOW)
        self.watchers = Watchers(
            plans,
            Kit(installation() / "assets", clock, lambda: None),
            Views(self.vision.capture, self.vision.tracker, lambda: NOW, clock),
            self.lanes,
            self.answers.answered,
            clock,
        )
        self.status = StatusReport(self.fsm, self.world, self.input.info(), version, lambda: NOW, self.watchers)
        telling = Telling(self.status, self.world, self.surface, self.bus, clock, lambda: NOW)
        self.fsm.on_change(telling.state_changed)
        acts = {**self.answers.acts(), **self.acts}
        parts = BotParts(self.keeper, self.world, telling, self.lanes, self.surface, self.input, self.stop, clock, acts)
        self.loop = BotLoop(parts)
        if not self.threaded:
            self.input.backend.claim()

    def open_window(self) -> FakeCapture:
        self.source = FakeCapture(ClientGeometry(*CLIENT))
        self.vision.capture.step()
        return self.source

    def close_window(self) -> None:
        assert self.source is not None
        self.source.closed = True
        self.source, closing = None, self.source
        self.clock.advance(0.2)
        self.vision.capture.step()
        assert closing.stopped

    def show(self, marker: tuple[int, int] | None = (120, 40)) -> None:
        assert self.source is not None
        self.source.emit(bgra(screen(marker)), self.clock.now())
        self.vision.capture.step()

    def told(self, kind: type) -> list[Any]:
        return [event for event in self.events.drain() if isinstance(event, kind)]


class MadeAgent:
    """A whole agent, on a real loopback port the system chose, with a replayed recording for a game."""

    def __init__(self, folder: Path, acts: Mapping[str, Act] | None = None, **settings: Any) -> None:
        self.folder = DataFolder(folder / "data")
        self.folder.make()
        self.store = Store(TOKEN)
        self.source: Callable[[], CaptureBackend | None] = lambda: None
        self.desktop: Desktop | None = None
        self.sent = FakeInput()
        self.real_input_opened = 0
        api = ApiSettings.model_construct(bind_host=IPv4Address("127.0.0.1"), port=0, token="env:API", allowed_hosts=())
        self.settings = AgentSettings(**settings).model_copy(update={"api": api})
        self.context: AppContext = build_context(
            Given(self.settings, self.folder, RingBufferHandler()),
            Outside(
                open_capture=lambda _title: self.source(),
                open_input=self.open_input,
                open_desktop=lambda: self.desktop,
                secrets=lambda _root: SecretResolver([self.store]),
            ),
            acts,
        )
        self.agent = Agent(self.context)

    def open_input(self) -> FakeInput:
        self.real_input_opened += 1
        return self.sent

    def play(self, folder: Path) -> None:
        self.source = lambda: ReplayBackend(folder)

    def start(self) -> None:
        self.agent.start()
        assert self.context.api.wait_listening(WAIT_S)

    def ask(self, path: str, body: object = None) -> tuple[int, bytes]:
        assert self.context.api.address is not None
        return ask(self.context.api.address, path, body)

    def status(self) -> dict[str, Any]:
        code, body = self.ask("/v1/status")
        return json.loads(body) if code == 200 else {}


def ask(address: tuple[str, int], path: str, body: object = None) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection(*address, timeout=WAIT_S)
    headers = {"Authorization": f"Bearer {TOKEN}"}
    try:
        if body is None:
            connection.request("GET", path, headers=headers)
        else:
            headers["Content-Type"] = "application/json"
            connection.request("POST", path, json.dumps(body).encode(), headers)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def own_threads() -> list[str]:
    """The agent's threads that are running."""
    return [thread.name for thread in threading.enumerate() if thread.name.startswith(OWN_THREADS)]


def on_any_port(settings: AgentSettings) -> AgentSettings:
    """``settings`` with a token from the test's store, on a port the system picks when it listens."""
    api = ApiSettings.model_construct(bind_host=IPv4Address("127.0.0.1"), port=0, token="env:API", allowed_hosts=())
    return settings.model_copy(update={"api": api})
