"""Ports of this machine."""

from __future__ import annotations

import socket

from ..api.settings import LOOPBACK
from .http_page import Address

CONNECT_S = 1.0


def free_port() -> int:
    """A port nobody listens on now, chosen by the system."""
    with socket.socket() as probe:
        probe.bind((LOOPBACK, 0))
        return int(probe.getsockname()[1])


def somebody_listens(address: Address) -> bool:
    """True when a connection is taken there."""
    try:
        with socket.create_connection((address.host, address.port), CONNECT_S):
            return True
    except OSError:
        return False
