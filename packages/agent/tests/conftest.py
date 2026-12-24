"""A local API on a free port of the loopback address, with a real control surface and made sources behind it."""

import http.client
import json
import socket
import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from ipaddress import IPv4Address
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
    auth,
    connection,
    places,
    server,
    tokens,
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
from maple_core.secrets import SecretResolver
from maple_core.timing import SYSTEM_CLOCK, Clock, Deadline, wait_until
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


class Store:
    """The machine's secrets, which counts how often it is asked: each attempt to listen asks once.

    ``error`` stands for a token that is there but cannot be read, ``refuses`` for a store that takes nothing.
    """

    scheme = "env"

    def __init__(self, token: str | None) -> None:
        self.token = token
        self.asked = 0
        self.error: Exception | None = None
        self.refuses = False
        self.written: list[str] = []

    def lock_file(self, name: str) -> Path | None:
        return None

    def get(self, name: str) -> str | None:
        self.asked += 1
        if self.error is not None:
            raise self.error
        return self.token

    def set(self, name: str, value: str) -> None:
        if self.refuses:
            raise PermissionError(13, "read-only")
        self.written.append(value)
        self.token = value


def any_free_port(allowed_hosts: tuple[str, ...] = ()) -> ApiSettings:
    """Port 0, which the settings themselves refuse."""
    return ApiSettings.model_construct(
        bind_host=IPv4Address("127.0.0.1"), port=0, token="env:API", allowed_hosts=allowed_hosts
    )


class Rig:
    """The API under test. The test's own thread is the bot thread."""

    def __init__(
        self, folder: Path, limits: ApiLimits, sources: dict[str, Any], store: "Store", clock: Clock = SYSTEM_CLOCK
    ) -> None:
        self.store = store
        self.token = TOKEN  # what this client shows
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
            any_free_port(),
            SecretResolver([store]),
            replace(made, **sources),
            limits,
            clock,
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
        given = {"Authorization": f"Bearer {self.token}"} if headers is None else headers
        if body is not None:
            given = {"Content-Type": "application/json", **given}
        try:
            connection.request(method, path, body, given)
            response = connection.getresponse()
            return Answer(response.status, response.headers, response.read())
        finally:
            connection.close()

    def stream(self) -> socket.socket:
        """An open event stream whose head has been read: it hears every event from now on."""
        sock = self.connect()
        self.send(sock, b"GET /v1/events HTTP/1.1\r\n$HOST\r\n$AUTH\r\n\r\n")
        head = self.read_until(sock, b"\r\n\r\n")
        assert head.startswith(b"HTTP/1.1 200 ")
        for line in (b"Content-Type: text/event-stream", b"Cache-Control: no-store", b"X-Accel-Buffering: no"):
            assert line + b"\r\n" in head
        assert b"Content-Length" not in head
        return sock

    def send(self, sock: socket.socket, data: bytes) -> None:
        """Send ``data`` with ``$HOST`` and ``$AUTH`` put in as the headers they stand for."""
        host, port = self.address
        data = data.replace(b"$HOST", f"Host: {host}:{port}".encode())
        sock.sendall(data.replace(b"$AUTH", f"Authorization: Bearer {self.token}".encode()))

    def raw(self, data: bytes) -> bytes:
        """What comes back for ``data`` (see ``send``), until the server closes."""
        with self.connect() as sock:
            self.send(sock, data)
            return self.rest(sock)

    def read_until(self, sock: socket.socket, end: bytes) -> bytes:
        """What comes up to and with ``end``, and nothing after it. Fails when the connection ends first."""
        data = b""
        while not data.endswith(end):
            block = sock.recv(1)
            assert block, f"the connection ended after {data!r}"
            data += block
        return data

    def rest(self, sock: socket.socket) -> bytes:
        blocks: list[bytes] = []
        while block := sock.recv(65536):
            blocks.append(block)
        return b"".join(blocks)

    def until(self, condition: Callable[[], bool]) -> None:
        wait_until(condition, Deadline.after(WAIT_S))


@pytest.fixture
def make_rig(tmp_path: Path) -> Iterator[Callable[..., Rig]]:
    """Builds a rig and starts it: ``limits``, ``store`` and ``clock``, and any field of ``ApiSources`` by its name."""
    rigs: list[Rig] = []

    def make(
        limits: ApiLimits | None = None, store: Store | None = None, clock: Clock = SYSTEM_CLOCK, **sources: Any
    ) -> Rig:
        rig = Rig(tmp_path, limits or ApiLimits(retry_s=0.05, accept_s=0.02), sources, store or Store(TOKEN), clock)
        rigs.append(rig)
        rig.api.start()
        if store is None:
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
        self.lines.append(f"{event} {fields}")

    def exception(self, event: str, **fields: object) -> None:
        self.lines.append(f"{event} {fields} {traceback.format_exc()}")

    debug = info = warning = error = write

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@pytest.fixture
def written(monkeypatch: pytest.MonkeyPatch) -> Written:
    """What the API logs while the test runs, tracebacks included."""
    lines = Written()
    for module in (auth, connection, places, server, tokens, version):
        monkeypatch.setattr(module, "log", lines)
    return lines
