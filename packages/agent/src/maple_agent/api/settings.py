"""Where the local API listens and where its token is kept, and how much it takes on."""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from ipaddress import IPv4Address
from typing import Annotated

from maple_core.secrets import is_secret_ref
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

DEFAULT_PORT = 7777  # the owner's choice; clear of the legacy status server (8377) and the VM tool's page (8378)
LOOPBACK = "127.0.0.1"
TOKEN_REF = "dpapi:agent_api_token"  # noqa: S105 (where the token is kept, not the token)


LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
HostName = Annotated[str, StringConstraints(pattern=rf"^{LABEL}(?:\.{LABEL})*$", max_length=253, to_lower=True)]
"""A host name as DNS has it: no port, no wildcard. Kept in lower case, because names are compared so."""


class ApiSettings(BaseModel):
    """The ``api`` part of the agent's settings."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    bind_host: IPv4Address = IPv4Address(LOOPBACK)
    """This machine only, unless it is set to the address of a network interface."""
    port: Annotated[int, Field(ge=1, le=65535)] = DEFAULT_PORT
    allowed_hosts: Annotated[tuple[HostName, ...], Field(max_length=16)] = ()
    """Names for this machine that a client may use in place of the address, such as ``<name>.nord``. No port."""
    token: str = TOKEN_REF
    """The reference to the token (ADR-0006), never the token itself."""

    @field_validator("token")
    @classmethod
    def _is_a_reference(cls, value: str) -> str:
        if not is_secret_ref(value):
            raise ValueError("a secret reference is needed here, such as dpapi:agent_api_token, not the token")
        return value


@dataclass(frozen=True, slots=True)
class ApiLimits:
    """What one client, and all of them together, can take from the agent. Constants, not settings."""

    connections: int = 32  # each is a thread; at most 16 of them can be event streams (MAX_LISTENERS)
    pending: int = 8  # of one address, without the token so far; one more, and the oldest is let go
    leaving: int = 4  # of one address, let go and not ended yet; past them its next connection is refused
    heavy: int = 2  # pages that take milliseconds of work (a picture, the logs, the memory, the files) at a time
    heavy_wait_s: float = 2.0  # for one of those to have its turn
    head_bytes: int = 16 * 1024  # request line and headers together
    body_bytes: int = 128 * 1024  # the largest valid envelope, 64 settings all in \\u escapes, is about 110 KB
    request_s: float = 5.0  # for the whole request to arrive, however it trickles in
    send_s: float = 10.0  # for a client to take one block of an answer
    transfer_s: float = 600.0  # for a whole file: 130 MB, a minigame round, at 0.2 MB/s
    linger_s: float = 1.0  # for a refused client to stop sending, so that the refusal reaches it
    linger_bytes: int = 256 * 1024  # and how much of what it sends is read meanwhile
    heartbeat_s: float = 15.0  # an event stream that says nothing for this long sends a comment
    look_s: float = 1.0  # how often a stream, or a client that takes no more, is looked at while nothing happens
    read_look_s: float = 0.1  # the same for a request that is still arriving: how soon its place comes free
    stream_queue: int = 1024  # events that wait for a slow client before the oldest is dropped
    retry_s: float = 30.0  # between two attempts to listen
    token_reread_s: float = (
        3.0  # between two looks into the store, which only traffic causes: how long an old token can last
    )
    accept_s: float = 0.25  # how soon the listening thread notices a stop
    close_s: float = 5.0  # for everything to end

    def __post_init__(self) -> None:
        if not all(0 < getattr(self, field.name) < math.inf for field in fields(self)):  # NaN is neither
            raise ValueError(f"limits must be positive and finite: {self}")
