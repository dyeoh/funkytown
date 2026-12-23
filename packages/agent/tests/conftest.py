"""A local API on a free port of the loopback address, with a real control surface and made sources behind it."""

import http.client
import json
import socket
import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import numpy as np
import pytest
from maple_agent.api import (
    ApiLimits,
    ApiSettings,
    ApiSources,
    DebugFiles,
    LocalApi,
    Metric,
    connection,
    server,
    version,
)
from maple_agent.control import Action, CommandContext, CommandRegistry, ControlSurface
from maple_contracts.api.v1 import (
    AgentStatus,
    BotState,
    CaptureBackendName,
    CaptureInfo,
    InputBackendName,
    InputInfo,
    MemoryResponse,
    RuneDetected,
)
from maple_contracts.common import ClientPoint, Contract, VersionInfo
from maple_core.bus import EventBus
from maple_core.secrets import EnvStore, SecretResolver
from maple_core.timing import Deadline, wait_until
from maple_vision.frames import Image
from pydantic import Field

WAIT_S = 20.0  # bound on every wait: reached only when something hangs
TOKEN = "test-token-0123456789-0123456789-abcdef"
NOW = datetime(2026, 12, 24, tzinfo=UTC)
VERSION = VersionInfo(package="maple-agent", version="2.0.0", git_sha="060744bd", started_at=NOW)


class Channel(Contract):
    channel: Annotated[int, Field(ge=1, le=30)]


def status(preset: str = "1") -> AgentStatus:
    return AgentStatus(
        state=BotState.ENABLED,
        state_since=NOW,
        preset=preset,
        capture=CaptureInfo(backend=CaptureBackendName.FAKE),
        input=InputInfo(backend=InputBackendName.NONE),
        version=VERSION,
    )


@dataclass
class Logs:
    records: list[dict[str, Any]] = field(default_factory=list)

    def tail(self, lines: int) -> list[dict[str, Any]]:
        return self.records[-lines:]


@dataclass
class Frames:
    frame: Image | None = None
    map: Image | None = None

    def screenshot(self) -> Image | None:
        return self.frame

    def minimap(self) -> Image | None:
        return self.map


@dataclass
class Answer:
    status: int
    headers: http.client.HTTPMessage
    body: bytes

    @property
    def json(self) -> Any:
        return json.loads(self.body)


class Rig:
    """The API under test. The test's own thread is the bot thread."""

    def __init__(self, folder: Path, limits: ApiLimits, sources: dict[str, Any], environ: dict[str, str]) -> None:
        self.bus = EventBus()
        self.ran: list[int] = []
        registry = CommandRegistry(actions=[Action("change_channel", Channel, self.change)], settings={"names": bool})
        self.surface = ControlSurface(registry, self.bus)
        self.logs = Logs()
        self.frames = Frames(np.full((60, 80, 3), 90, np.uint8), np.full((20, 30, 3), 40, np.uint8))
        self.folder = folder
        made = ApiSources(
            control=self.surface,
            version=VERSION,
            logs=self.logs,
            frames=self.frames,
            files=DebugFiles({"debug": folder / "debug", "captcha": folder / "captcha"}),
            metrics=lambda: [Metric("maple_loop_ms", "One turn", 1.5)],
            memory=lambda _top: MemoryResponse(memory=None, processes=[]),
        )
        self.api = LocalApi(
            ApiSettings(port=0, token="env:API"),
            SecretResolver([EnvStore(environ)]),
            replace(made, **sources),
            limits,
        )

    def change(self, arguments: Channel, _context: CommandContext) -> None:
        self.ran.append(arguments.channel)

    def publish(self, preset: str) -> None:
        self.surface.publish_snapshot(lambda: status(preset))

    def rune(self, x: int) -> None:
        """An event, told apart by its ``x``."""
        self.bus.publish(RuneDetected(ts=NOW, position=ClientPoint(x=x, y=0)))

    @property
    def address(self) -> tuple[str, int]:
        assert self.api.address is not None
        return self.api.address

    @property
    def listeners(self) -> int:
        return len(self.surface._hub._queues)

    def connect(self) -> socket.socket:
        return socket.create_connection(self.address, timeout=WAIT_S)

    def ask(
        self, path: str, method: str = "GET", body: bytes | None = None, headers: dict[str, str] | None = None
    ) -> Answer:
        connection = http.client.HTTPConnection(*self.address, timeout=WAIT_S)
        try:
            connection.request(method, path, body, {"Authorization": f"Bearer {TOKEN}"} if headers is None else headers)
            response = connection.getresponse()
            return Answer(response.status, response.headers, response.read())
        finally:
            connection.close()

    def stream(self) -> socket.socket:
        """An open event stream whose head has been read: it hears every event from now on."""
        sock = self.connect()
        sock.sendall(f"GET /v1/events HTTP/1.1\r\nAuthorization: Bearer {TOKEN}\r\n\r\n".encode())
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += sock.recv(1)
        assert head.startswith(b"HTTP/1.1 200 ")
        assert b"Content-Type: text/event-stream\r\n" in head
        assert b"Content-Length" not in head
        return sock

    def raw(self, data: bytes) -> bytes:
        """What comes back for ``data``, until the server closes."""
        with self.connect() as sock:
            sock.sendall(data)
            return self.rest(sock)

    def rest(self, sock: socket.socket) -> bytes:
        blocks: list[bytes] = []
        while block := sock.recv(65536):
            blocks.append(block)
        return b"".join(blocks)

    def until(self, condition: Callable[[], bool]) -> None:
        wait_until(condition, Deadline.after(WAIT_S))


@pytest.fixture
def make_rig(tmp_path: Path) -> Iterator[Callable[..., Rig]]:
    """Builds a rig and starts it: ``limits`` and ``environ``, and any field of ``ApiSources`` by its name."""
    rigs: list[Rig] = []

    def make(limits: ApiLimits | None = None, environ: dict[str, str] | None = None, **sources: Any) -> Rig:
        given = {"API": TOKEN} if environ is None else environ
        rig = Rig(tmp_path, limits or ApiLimits(retry_s=0.05, accept_s=0.02), sources, given)
        rigs.append(rig)
        rig.api.start()
        if environ is None:
            assert rig.api.wait_listening(WAIT_S)
        return rig

    yield make
    for rig in rigs:
        rig.surface.close()
        assert rig.api.close()


@pytest.fixture
def rig(make_rig: Callable[..., Rig]) -> Rig:
    return make_rig()


class Written:
    """Stands in for the modules' loggers: another test may have configured logging, and the real ones keep that."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def write(self, event: str, **fields: object) -> None:
        self.lines.append(f"{event} {fields} {traceback.format_exc()}")

    debug = info = warning = error = exception = write

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@pytest.fixture
def written(monkeypatch: pytest.MonkeyPatch) -> Written:
    """What the API logs while the test runs, tracebacks included."""
    lines = Written()
    for module in (connection, server, version):
        monkeypatch.setattr(module, "log", lines)
    return lines
