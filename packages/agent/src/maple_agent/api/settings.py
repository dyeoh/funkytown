"""Where the local API listens and where its token is kept, and how much it takes on."""

from __future__ import annotations

from dataclasses import dataclass, fields
from ipaddress import IPv4Address
from typing import Annotated

from maple_core.secrets import is_secret_ref
from pydantic import BaseModel, ConfigDict, Field, field_validator

DEFAULT_PORT = 8379  # 8377 is the legacy status server and 8378 the VM tool's page: all may run on one machine
LOOPBACK = "127.0.0.1"
TOKEN_REF = "dpapi:agent_api_token"  # noqa: S105 (where the token is kept, not the token)


class ApiSettings(BaseModel):
    """The ``api`` part of the agent's settings."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    bind_host: IPv4Address = IPv4Address(LOOPBACK)
    """This machine only, unless it is set to the address of a network interface."""
    port: Annotated[int, Field(ge=0, le=65535)] = DEFAULT_PORT
    """0 takes any free port, which is for tests."""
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
    refusals: int = 4  # threads that only say "too many"; past them a connection is closed without a word
    head_bytes: int = 16 * 1024  # request line and headers together
    body_bytes: int = 128 * 1024  # the largest valid envelope, 64 settings all in \\u escapes, is about 110 KB
    request_s: float = 5.0  # for the whole request to arrive, however it trickles in
    send_s: float = 10.0  # for a client to take one block of an answer
    linger_s: float = 1.0  # for a refused client to stop sending, so that the refusal reaches it
    heartbeat_s: float = 15.0  # an event stream that says nothing for this long sends a comment
    look_s: float = 1.0  # how often a thread that waits for its client looks whether the API is stopping
    stream_queue: int = 1024  # events that wait for a slow client before the oldest is dropped
    retry_s: float = 30.0  # between two attempts to listen
    accept_s: float = 0.25  # how soon the listening thread notices a stop
    close_s: float = 5.0  # for everything to end

    def __post_init__(self) -> None:
        if any(getattr(self, field.name) <= 0 for field in fields(self)):
            raise ValueError(f"limits must be positive: {self}")
