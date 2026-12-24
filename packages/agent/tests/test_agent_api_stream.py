"""The event stream over real HTTP: the frames, the heartbeat, slow and vanished clients, and the listeners."""

import socket
import struct
import sys
import threading
from datetime import UTC, datetime
from itertools import count
from typing import Any

import pytest
from maple_agent.api import ApiLimits
from maple_agent.api.stream import BATCH_EVENTS, framed, next_batch
from maple_agent.control.events import MAX_LISTENERS
from maple_contracts.api.v1 import Alert, AlertSeverity, EventEnvelope, RuneDetected, UnknownEvent
from maple_contracts.common import ErrorResponse

WAIT_S = 20.0
NOW = datetime(2026, 12, 24, tzinfo=UTC)
QUICK = ApiLimits(accept_s=0.02, look_s=0.02, heartbeat_s=0.05)


def frames(sock: socket.socket, count: int) -> list[bytes]:
    """The next ``count`` events or comments, each without its blank line."""
    data = b""
    while data.count(b"\n\n") < count:
        block = sock.recv(1)
        assert block, "the stream ended early"
        data += block
    return data.split(b"\n\n")[:count]


def read(frame: bytes) -> EventEnvelope:
    """The envelope in a frame, after checking the fields around it."""
    first, second, third = frame.decode().split("\n")
    envelope = EventEnvelope.model_validate_json(third.removeprefix("data: "))
    assert (first, second) == (f"id: {envelope.seq}", f"event: {envelope.event.type}")
    return envelope


def rune_x(envelope: EventEnvelope) -> int:
    assert isinstance(envelope.event, RuneDetected)
    return envelope.event.position.x


def test_events_arrive_in_order_framed_as_the_contract_says(rig: Any):
    with rig.stream() as sock:
        for x in range(3):
            rig.rune(x)
        got = [read(frame) for frame in frames(sock, 3)]
    assert [(envelope.seq, rune_x(envelope)) for envelope in got] == [(1, 0), (2, 1), (3, 2)]


def test_a_snapshot_read_after_the_stream_was_opened_says_which_events_it_holds(rig: Any):
    rig.rune(0)
    with rig.stream() as sock:
        rig.rune(1)
        rig.publish("1")
        shown = rig.ask("/v1/status").json
        first = read(frames(sock, 1)[0])
    assert (shown["event_seq"], first.seq, shown["stream_id"]) == (2, 2, first.stream_id)


def test_last_event_id_is_ignored(rig: Any):
    for x in range(5):
        rig.rune(x)
    with rig.connect() as sock:
        rig.send(sock, b"GET /v1/events HTTP/1.1\r\n$HOST\r\n$AUTH\r\nLast-Event-ID: 2\r\n\r\n")
        rig.read_until(sock, b"\r\n\r\n")
        rig.rune(5)
        assert rig.read_until(sock, b"\n").startswith(b"id: 6\n")


def test_a_type_with_a_line_end_in_it_forges_no_field():
    event = UnknownEvent(type="a\ndata: forged")
    frame = framed(EventEnvelope(stream_id="s", seq=1, event=event))
    assert frame.startswith(b"id: 1\nevent: unknown\ndata: {")
    assert frame.count(b"\n") == 4


def test_text_with_line_ends_stays_on_one_line():
    event = Alert(ts=NOW, severity=AlertSeverity.INFO, code="x", message="a\nb\r\n\ndata: c\u2028d")
    frame = framed(EventEnvelope(stream_id="s", seq=1, event=event))
    assert frame.endswith(b"\n\n")
    assert read(frame.removesuffix(b"\n\n")).event == event
    assert frame.count(b"\n") == 4
    assert b"\r" not in frame


def test_a_quiet_stream_sends_comments(make_rig: Any):
    rig = make_rig(QUICK)
    with rig.stream() as sock:
        assert all(comment.startswith(b":") for comment in frames(sock, 3))
        rig.rune(1)
        while (frame := frames(sock, 1)[0]).startswith(b":"):
            pass
        assert read(frame).seq == 1


@pytest.mark.parametrize("abrupt", [False, True])
def test_a_client_that_drops_gives_its_listener_back_without_an_event(make_rig: Any, abrupt: bool):
    rig = make_rig(ApiLimits(accept_s=0.02, look_s=0.02))  # a heartbeat is far away
    sock = rig.stream()
    assert rig.listeners == 1
    if abrupt:  # a reset, as when the program is killed
        sock.setsockopt(
            socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0)
        )
    sock.close()
    rig.until(lambda: rig.listeners == 0 and rig.api.connections == 0)


def test_a_client_that_drops_while_events_flow_gives_its_listener_back(rig: Any):
    sock = rig.stream()
    rig.rune(0)
    frames(sock, 1)
    sock.close()

    def noticed() -> bool:
        rig.rune(1)
        return rig.listeners == 0

    rig.until(noticed)


def big_alert() -> Alert:
    return Alert(ts=NOW, severity=AlertSeverity.INFO, code="x", message="x" * 100_000)


def test_a_client_that_does_not_read_is_cut_off_and_never_holds_up_the_publisher(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, look_s=0.05, send_s=0.2, stream_queue=8))
    published = count()
    with rig.stream():

        def cut_off() -> bool:
            assert next(published) < 2000  # 200 MB: no socket's buffers hold that
            rig.bus.publish(big_alert())
            return rig.listeners == 0

        rig.until(cut_off)


def test_a_backlog_is_sent_in_batches_of_a_bounded_size(rig: Any):
    with rig.surface.listen(200) as listener:
        for _ in range(3):
            rig.bus.publish(big_alert())
        for x in range(100):
            rig.rune(x)
        sizes = [next_batch(listener, 0.0).count(b"id: ") for _ in range(6)]
    assert sizes == [1, 1, 1, BATCH_EVENTS, 100 - BATCH_EVENTS, 0]


def test_a_slow_client_sees_the_gap_in_the_numbers(make_rig: Any, monkeypatch: pytest.MonkeyPatch):
    framing, go_on = threading.Event(), threading.Event()

    def slowly(envelope: EventEnvelope) -> bytes:
        framing.set()
        assert go_on.wait(WAIT_S)
        return framed(envelope)

    monkeypatch.setattr("maple_agent.api.stream.framed", slowly)
    rig = make_rig(ApiLimits(accept_s=0.02, stream_queue=4))
    with rig.stream() as sock:
        rig.rune(1)
        assert framing.wait(WAIT_S)  # the first event is taken, and nothing else is until it is framed
        for x in range(2, 12):
            rig.rune(x)
        go_on.set()
        assert [read(frame).seq for frame in frames(sock, 5)] == [1, 8, 9, 10, 11]


def test_a_half_closed_connection_ends_the_stream(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, look_s=0.02))
    with rig.stream() as sock:
        sock.shutdown(socket.SHUT_WR)
        assert rig.rest(sock) == b""  # as the contract says: a client keeps its sending side open
    rig.until(lambda: rig.listeners == 0)


def test_one_stream_too_many_is_a_503_and_a_place_comes_free(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, look_s=0.02))
    socks = [rig.stream() for _ in range(MAX_LISTENERS)]
    refused = rig.ask("/v1/events")
    assert refused.status == 503
    assert "listeners" in str(ErrorResponse.model_validate_json(refused.body).detail)
    assert rig.ask("/v1/version").status == 200  # the reads still work
    socks.pop().close()
    rig.until(lambda: rig.listeners == MAX_LISTENERS - 1)
    socks.append(rig.stream())
    for sock in socks:
        sock.close()
    rig.until(lambda: rig.listeners == 0)


def test_the_streams_end_with_the_surface_after_its_last_events(rig: Any):
    with rig.stream() as sock:
        rig.rune(1)
        rig.surface.close()
        rest = rig.rest(sock)
    assert rest.count(b"id: ") == 1
    rig.until(lambda: rig.api.connections == 0)


def test_a_stream_that_fails_is_logged_and_gives_its_listener_back(
    rig: Any, written: Any, monkeypatch: pytest.MonkeyPatch
):
    def broken(_envelope: EventEnvelope) -> bytes:
        raise ValueError("no such frame")

    monkeypatch.setattr("maple_agent.api.stream.framed", broken)
    with rig.stream() as sock:
        rig.rune(1)
        assert rig.rest(sock) == b""
    rig.until(lambda: rig.listeners == 0)
    assert written.text.count("api.request_failed") == 1
