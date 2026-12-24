"""One handler for each route of the contract's table. They run on the API's threads."""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from maple_contracts.api.v1 import (
    CommandEnvelope,
    LogLevel,
    LogLine,
    LogsQuery,
    MemoryQuery,
    ScreenshotQuery,
)
from maple_contracts.common import ClientBox
from maple_core.timing import sleep
from maple_vision.encoding import encode_jpeg, encode_png
from maple_vision.frames import Image
from pydantic import BaseModel

from ..control import EventListener, TooManyListenersError
from .errors import ApiError
from .files import OpenFile
from .metrics import render
from .settings import ApiLimits
from .sources import ApiSources
from .text import sendable, sendable_value


@dataclass(frozen=True, slots=True)
class Call:
    """A request that has been checked against its route."""

    segments: Mapping[str, str]
    query: Any  # the route's query model
    body: Any = None  # the route's request model


LOG_BLOCK = 250
LOG_PAUSE_S = 0.001
WITHHELD_FIELDS = frozenset({"token_fingerprint", "old_token_fingerprint", "new_token_fingerprint"})
"""Fields of the token's own events (``tokens``, ``auth``): nothing about the token leaves over the API (ADR-0007)."""

Reply = bytes | OpenFile | EventListener
"""A body, a file to send, or a listener to stream. Whoever gets one of the last two closes it."""
Handler = Callable[[Call], Reply]
Key = tuple[str, str]  # method and path, as in the route table


class Handlers:
    """The routes' answers, from the ``ApiSources`` alone."""

    def __init__(self, sources: ApiSources, limits: ApiLimits) -> None:
        self._sources = sources
        self._stream_queue = limits.stream_queue
        self._heavy_wait_s = limits.heavy_wait_s
        self._turns = threading.BoundedSemaphore(limits.heavy)

    def table(self) -> Mapping[Key, Handler]:
        """The handler of each route."""
        return {
            ("GET", "/v1/health"): lambda _call: b"",
            ("GET", "/v1/version"): lambda _call: _json(self._sources.version),
            ("GET", "/v1/status"): self.status,
            ("GET", "/v1/logs"): self._in_turn(self.logs),
            ("GET", "/v1/screenshot"): self._in_turn(self.screenshot),
            ("GET", "/v1/minimap"): self._in_turn(self.minimap),
            ("GET", "/v1/metrics"): lambda _call: render(self._sources.metrics()).encode("utf-8", "replace"),
            ("GET", "/v1/memory"): self._in_turn(self.memory),
            ("GET", "/v1/debug/files"): self._in_turn(self.files),
            ("GET", "/v1/debug/files/{root}/{folder}/{name}"): self._in_turn(self.file),
            ("POST", "/v1/commands"): self.submit,
            ("GET", "/v1/commands/{command_id}"): self.command,
            ("GET", "/v1/events"): self.events,
        }

    def _in_turn(self, handler: Handler) -> Handler:
        """``handler``, run by few threads at a time.

        Its work competes with the bot thread for the interpreter and the processor, so what many
        clients ask for at once is done one after the other, or refused.
        """

        def run(call: Call) -> Reply:
            if not self._turns.acquire(timeout=self._heavy_wait_s):
                raise ApiError(503, ["too many large pages are asked for at once"])
            try:
                return handler(call)
            finally:
                self._turns.release()

        return run

    def status(self, _call: Call) -> bytes:
        """The newest snapshot; 503 before the first."""
        snapshot = self._sources.control.snapshot()
        if snapshot is None:
            raise ApiError(503, ["the bot has not published a snapshot yet"])
        return _json(snapshot)

    def logs(self, call: Call) -> bytes:
        """The newest log records, oldest first."""
        query: LogsQuery = call.query
        return logs_page(self._sources.logs.tail(query.lines)[-query.lines :])

    def screenshot(self, call: Call) -> bytes:
        """The newest frame, or a part of it, as a JPEG."""
        query: ScreenshotQuery = call.query
        frame = self._sources.frames.screenshot()
        if frame is None:
            raise ApiError(503, ["there is no frame"])
        return encode_jpeg(part_of(frame, query.box), query.quality)

    def minimap(self, _call: Call) -> bytes:
        """The minimap as a PNG."""
        minimap = self._sources.frames.minimap()
        if minimap is None:
            raise ApiError(503, ["there is no minimap"])
        return encode_png(minimap)

    def memory(self, call: Call) -> bytes:
        """The machine's memory and who has most of it."""
        query: MemoryQuery = call.query
        return _json(self._sources.memory(query.top))

    def files(self, _call: Call) -> bytes:
        """The listing of saved files."""
        return _json(self._sources.files.listing())

    def file(self, call: Call) -> OpenFile:
        """One file of that listing."""
        found = self._sources.files.open(**call.segments)
        if found is None:
            raise ApiError(404)
        return found

    def submit(self, call: Call) -> bytes:
        """Hand a valid envelope to the control surface. The only thing a client can make happen."""
        envelope: CommandEnvelope = call.body
        return _json(self._sources.control.submit(envelope))

    def command(self, call: Call) -> bytes:
        """Where a command is in its life."""
        status = self._sources.control.command(call.segments["command_id"])
        if status is None:
            raise ApiError(404)
        return _json(status)

    def events(self, _call: Call) -> EventListener:
        """A listener for the connection to stream from."""
        try:
            return self._sources.control.listen(self._stream_queue)
        except TooManyListenersError as exc:
            raise ApiError(503, ["too many listeners"]) from exc


def part_of(frame: Image, box: ClientBox | None) -> Image:
    """``box`` of the frame, cut to the frame's edges."""
    if box is None:
        return frame
    part = frame[box.y1 : box.y2, box.x1 : box.x2]
    if part.size == 0:
        raise ApiError(422, ["region: it lies outside the frame"])
    return part


def logs_page(records: Sequence[Mapping[str, Any]]) -> bytes:
    """The records as the JSON of a ``LogsResponse``, made a block at a time.

    Made in one go, 2000 records keep the interpreter busy for about 8 ms, and the bot thread
    was seen to wake up to 9 ms late. A block keeps it for about 1 ms, and the pauses let the bot
    thread in. On Windows a pause lasts up to one tick of the default timer, 15.6 ms, whatever is
    asked for: 2000 records have 7 of them and take about 0.12 s, and the usual 100 have none.
    """
    lines: list[bytes] = []
    for start in range(0, len(records), LOG_BLOCK):
        if start:
            sleep(LOG_PAUSE_S)
        lines.extend(_json(log_line(record)) for record in records[start : start + LOG_BLOCK])
    return b'{"lines":[' + b",".join(lines) + b"]}"


def log_line(record: Mapping[str, Any]) -> LogLine:
    """A record of the ring buffer as the contract shows it, without what is said about the token."""
    fields = {name: value for name, value in record["fields"].items() if name not in WITHHELD_FIELDS}
    return LogLine(
        ts=record["ts"],
        level=LogLevel(record["level"]),
        event=sendable(str(record["event"])),
        logger=sendable(str(record["logger"])),
        fields=sendable_value(fields),
    )


def _json(model: BaseModel) -> bytes:
    return model.model_dump_json().encode()
