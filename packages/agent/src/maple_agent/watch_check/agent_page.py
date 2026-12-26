"""The agent as its own API shows it (ADR-0007). The token is read here, on the machine, and never written down."""

from __future__ import annotations

import http.client
import re
import threading
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from uuid import uuid4

from maple_contracts.api.v1 import (
    Alert,
    BotCommand,
    BotRequest,
    CommandAck,
    CommandEnvelope,
    EventEnvelope,
    LieDetectorDetected,
    RuneDetected,
    StatusResponse,
)
from maple_core.secrets import SecretResolver
from maple_core.timing import AbortToken
from pydantic import ValidationError

from ..api.tokens import TokenError, read_token
from ..watch import What
from .http_page import OK, Address, PageError, Request, fetch
from .sightings import AgentSighting, whole_ms

TIMEOUT_S = 4.0
STREAM_TIMEOUT_S = 40.0  # the agent says something every 15 s
RECONNECT_S = 3.0  # as the API asks of a client
SAMPLE = re.compile(r"^(\w+)(?:\{watcher=\"(\w+)\"\})? (\S+)$")
SEEN_EVENTS = frozenset({"rune_detected", "lie_detector_detected", "alert"})


@dataclass(frozen=True, slots=True)
class Metrics:
    """One reading of ``/v1/metrics``: values by name, and by name and watcher."""

    values: Mapping[tuple[str, str], float]

    def get(self, name: str, watcher: str = "") -> float | None:
        """The figure ``maple_<name>``; None when the agent does not give it."""
        return self.values.get((f"maple_{name}", watcher))

    def watchers(self) -> tuple[str, ...]:
        """The watchers the agent has figures of."""
        return tuple(sorted(watcher for name, watcher in self.values if name == "maple_watcher_on"))


def parse_metrics(text: str) -> Metrics:
    """The samples in Prometheus text. Comments and labels other than the watcher's are left out."""
    matches = (SAMPLE.match(line) for line in text.splitlines())
    return Metrics({(match[1], match[2] or ""): float(match[3]) for match in matches if match is not None})


class AgentPage:
    """Asks the agent, with the token of its store."""

    def __init__(self, address: Address, secrets: SecretResolver, token_ref: str) -> None:
        self.address = address
        self._secrets = secrets
        self._ref = token_ref

    def headers(self) -> dict[str, str]:
        """What proves who asks. ``PageError`` while the agent has made no token yet."""
        try:
            token = read_token(self._secrets, self._ref)
        except TokenError as exc:
            raise PageError(f"the agent's token cannot be used: {exc.reason}") from None
        if token is None:
            raise PageError("the agent has no token yet")
        return {"Authorization": f"Bearer {token}"}

    def status(self) -> StatusResponse:
        """``/v1/status``."""
        data = fetch(self.address, Request("/v1/status", TIMEOUT_S, self.headers()))
        try:
            return StatusResponse.model_validate_json(data)
        except ValidationError:
            raise PageError(f"{self.address} is not this agent") from None

    def metrics(self) -> Metrics:
        """``/v1/metrics``."""
        return parse_metrics(fetch(self.address, Request("/v1/metrics", TIMEOUT_S, self.headers())).decode())

    def stop(self) -> None:
        """Ask it to end. ``PageError`` when it does not take the command."""
        name = uuid4().hex
        envelope = CommandEnvelope(
            command_id=name, idempotency_key=name, command=BotRequest(command=BotCommand.STOP), expires_in_s=10
        )
        headers = {**self.headers(), "Content-Type": "application/json"}
        body = envelope.model_dump_json().encode()
        ack = CommandAck.model_validate_json(fetch(self.address, Request("/v1/commands", TIMEOUT_S, headers, body)))
        if not ack.accepted:
            raise PageError(f"the agent refused to stop: {ack.reason}")


def sighting_of(envelope: EventEnvelope) -> AgentSighting | None:
    """What a watcher has seen, out of its event; None for any other event."""
    event = envelope.event
    if isinstance(event, RuneDetected):
        what = What.RUNE.value
    elif isinstance(event, LieDetectorDetected):
        what = event.variant
    elif isinstance(event, Alert) and event.code in {what.value for what in What}:
        what = event.code
    else:
        return None
    return AgentSighting(what, whole_ms(event.ts), event.frame_seq, event.score, in_events=True)


class EventReader:
    """Reads ``/v1/events`` on a thread of its own and keeps what the watchers have seen."""

    def __init__(self, page: AgentPage) -> None:
        self._page = page
        self._abort = AbortToken()
        self._lock = threading.Lock()
        self._sightings: list[AgentSighting] = []
        self._last_seq: int | None = None
        self.lost_events = 0  # numbers that were missing in the stream
        self.connections = 0
        self._thread = threading.Thread(target=self._run, name="check-events", daemon=True)

    @property
    def sightings(self) -> list[AgentSighting]:
        """What has been heard so far."""
        with self._lock:
            return list(self._sightings)

    def start(self) -> None:
        """Listen. The stream is opened again when it ends."""
        self._thread.start()

    def stop(self, timeout_s: float) -> None:
        """Wait for the end of the stream, which the agent's end brings, and listen no more."""
        self._abort.fire("the check is over")
        if self._thread.ident is not None:
            self._thread.join(timeout_s)

    def _run(self) -> None:
        while True:
            with suppress(OSError, http.client.HTTPException, PageError, ValidationError):  # the agent may have ended
                self._listen()
            if self._abort.wait(RECONNECT_S):
                return

    def _listen(self) -> None:
        connection = http.client.HTTPConnection(
            self._page.address.host, self._page.address.port, timeout=STREAM_TIMEOUT_S
        )
        try:
            connection.request("GET", "/v1/events", headers=self._page.headers())
            response = connection.getresponse()
            if response.status != OK:
                return
            self.connections += 1
            kind = ""
            while line := response.readline():
                name, _, value = line.decode().rstrip("\n").partition(": ")
                if name == "id":
                    self._count(int(value))
                elif name == "event":
                    kind = value
                elif name == "data" and kind in SEEN_EVENTS:
                    self._keep(sighting_of(EventEnvelope.model_validate_json(value)))
        finally:
            connection.close()

    def _count(self, seq: int) -> None:
        if self._last_seq is not None:
            self.lost_events += max(0, seq - self._last_seq - 1)
        self._last_seq = seq

    def _keep(self, sighting: AgentSighting | None) -> None:
        if sighting is not None:
            with self._lock:
                self._sightings.append(sighting)
