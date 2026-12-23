"""The local API over real HTTP: every route, every answer, the token and the limits of a request."""

import json
import logging
import socket
from collections.abc import Callable
from typing import Any

import cv2
import numpy as np
import pytest
from maple_agent.api import ApiLimits, OpenFile
from maple_agent.api.errors import ApiError
from maple_contracts.api.v1 import (
    AGENT_API_V1,
    PROBLEMS,
    BotRequest,
    CommandAck,
    CommandEnvelope,
    CommandState,
    CommandStatus,
    LogLevel,
    LogsResponse,
    MachineMemory,
    MemoryResponse,
    RejectReason,
    StatusResponse,
)
from maple_contracts.common import ErrorResponse, VersionInfo
from maple_core.logging import RingBufferHandler
from maple_core.timing import NEVER

TOKEN = "test-token-0123456789-0123456789-abcdef"
AUTH = f"Authorization: Bearer {TOKEN}\r\n".encode()


def envelope(name: str = "c1", channel: int = 3) -> dict[str, Any]:
    command = {"kind": "action", "name": "change_channel", "args": {"channel": channel}}
    return {"command_id": name, "idempotency_key": name, "command": command}


def problem(answer: Any, status: int) -> ErrorResponse:
    """The answer as an ``ErrorResponse``, after checking that it is the one for ``status``."""
    assert answer.status == status
    body = ErrorResponse.model_validate_json(answer.body)
    assert body.code == PROBLEMS[status].code
    return body


# --- the reads ------------------------------------------------------------------------


def test_health_needs_no_token_and_has_no_body(rig: Any):
    answer = rig.ask("/v1/health", headers={})
    assert (answer.status, answer.body) == (200, b"")


def test_version_and_status_are_the_contracts_models(rig: Any):
    assert VersionInfo.model_validate_json(rig.ask("/v1/version").body).git_sha == "060744bd"
    problem(rig.ask("/v1/status"), 503)  # before the first snapshot
    rig.publish("7")
    shown = StatusResponse.model_validate_json(rig.ask("/v1/status").body)
    assert (shown.preset, shown.event_seq) == ("7", 0)


def test_logs_give_the_newest_records_and_the_ring_buffer_is_a_source(make_rig: Any):
    ring = RingBufferHandler()
    rig = make_rig(logs=ring)
    logger = logging.getLogger("maple.test.api")
    logger.setLevel("DEBUG")
    logger.addHandler(ring)
    for number in range(150):
        logger.warning("line %d", number, extra={"number": number, "lost": float("nan")})
    logger.log(25, "a level of its own \udc80")
    lines = LogsResponse.model_validate_json(rig.ask("/v1/logs").body).lines
    assert len(lines) == 100
    assert (lines[-2].event, lines[-2].fields) == ("line 149", {"number": 149, "lost": None})
    assert (lines[-1].level, lines[-1].event) == (LogLevel.UNKNOWN, "a level of its own ?")
    assert len(rig.ask("/v1/logs?lines=2").json["lines"]) == 2


def test_a_screenshot_is_a_jpeg_of_the_region_asked_for(rig: Any):
    def shape(query: str) -> tuple[int, ...]:
        answer = rig.ask(f"/v1/screenshot{query}")
        assert (answer.status, answer.headers["Content-Type"]) == (200, "image/jpeg")
        return cv2.imdecode(np.frombuffer(answer.body, np.uint8), cv2.IMREAD_COLOR).shape

    assert shape("") == (60, 80, 3)
    assert shape("?region=10,20,30,15&quality=50") == (15, 30, 3)
    assert shape("?region=70,50,500,500") == (10, 10, 3)  # cut to the frame
    assert shape("?region=1%2C2%2C3%2C4") == (4, 3, 3)
    outside = problem(rig.ask("/v1/screenshot?region=80,0,5,5"), 422)
    assert "outside" in str(outside.detail)


def test_the_minimap_is_a_png_without_loss(rig: Any):
    answer = rig.ask("/v1/minimap")
    assert answer.headers["Content-Type"] == "image/png"
    assert np.array_equal(cv2.imdecode(np.frombuffer(answer.body, np.uint8), cv2.IMREAD_COLOR), rig.frames.map)


def test_without_a_frame_the_pictures_are_unavailable(rig: Any):
    rig.frames.frame = rig.frames.map = None
    problem(rig.ask("/v1/screenshot"), 503)
    problem(rig.ask("/v1/minimap"), 503)


def test_metrics_are_prometheus_text(rig: Any):
    answer = rig.ask("/v1/metrics")
    assert answer.headers["Content-Type"] == "text/plain; version=0.0.4; charset=utf-8"
    assert answer.body == b"# HELP maple_loop_ms One turn\n# TYPE maple_loop_ms gauge\nmaple_loop_ms 1.5\n"


def test_memory_gets_the_number_of_programs_asked_for(make_rig: Any):
    asked: list[int] = []
    machine = MachineMemory(total_mb=6144, free_mb=3000, used_percent=51, commit_mb=5000, commit_limit_mb=9000)

    def memory(top: int) -> MemoryResponse:
        asked.append(top)
        return MemoryResponse(memory=machine, processes=[])

    rig = make_rig(memory=memory)
    assert MemoryResponse.model_validate_json(rig.ask("/v1/memory").body).memory == machine
    rig.ask("/v1/memory?top=3")
    assert asked == [15, 3]


def test_a_file_of_the_listing_is_sent_whole(rig: Any):
    folder = rig.folder / "debug" / "rolling"
    folder.mkdir(parents=True)
    content = bytes(range(256)) * 1000  # more than one block
    (folder / "shot-1.png").write_bytes(content)
    assert rig.ask("/v1/debug/files").json == {"folders": {"debug/rolling": ["shot-1.png"]}}
    answer = rig.ask("/v1/debug/files/debug/rolling/shot-1.png")
    assert (answer.status, answer.headers["Content-Type"]) == (200, "application/octet-stream")
    assert answer.body == content


def test_a_file_cut_short_while_it_is_sent_ends_the_connection_and_is_closed(make_rig: Any):
    file = (make_rig().folder / "short.log").open("w+b")

    class Files:
        def open(self, **_segments: str) -> OpenFile:
            return OpenFile(file, 10)

    rig = make_rig(files=Files())
    answer = rig.raw(b"GET /v1/debug/files/a/b/c.log HTTP/1.1\r\n" + AUTH + b"\r\n")
    assert b"Content-Length: 10\r\n" in answer
    assert answer.endswith(b"\r\n\r\n")
    assert file.closed


@pytest.mark.parametrize(
    "path",
    [
        "debug/rolling/..",
        "debug/../secret.png",
        "../debug/secret.png",
        "debug/rolling/../../secret.png",
        "debug/rolling/%2e%2e",
        "debug/rolling%2fshot.png/x",
        "debug/rolling/..%5c..%5csecret.png",
        "debug/rolling/..\\secret.png",
        "debug/rolling/C:secret.png",
        "C:/Windows/win.ini",
        "debug/rolling/shot.png::$DATA",
        "debug/rolling/shot.png:hidden.png",
        "debug/rolling/NUL",
        "debug/rolling/con.png",
        "debug/rolling/shot.png.",
        "debug/rolling/SHOT.PNG",
        "debug/rolling/notes.txt",
        "debug/rolling/",
        "debug//shot.png",
        "nowhere/rolling/shot.png",
        "/etc/passwd",
    ],
)
def test_no_path_leads_out_of_the_listing(rig: Any, path: str):
    folder = rig.folder / "debug" / "rolling"
    folder.mkdir(parents=True)
    for file in (folder / "shot.png", folder / "notes.txt", rig.folder / "secret.png", rig.folder / "debug/secret.png"):
        file.write_bytes(b"x")
    assert rig.ask("/v1/debug/files/debug/rolling/shot.png").status == 200
    problem(rig.ask(f"/v1/debug/files/{path}"), 404)


# --- commands -------------------------------------------------------------------------


def test_a_command_is_acknowledged_run_by_the_bot_thread_and_looked_up(rig: Any):
    sent = json.dumps(envelope()).encode()
    ack = CommandAck.model_validate_json(rig.ask("/v1/commands", "POST", sent).body)
    assert (ack.accepted, ack.state) == (True, CommandState.QUEUED)
    assert rig.ran == []  # nothing runs on the API's thread
    assert rig.surface.run_next(NEVER)
    assert rig.ran == [3]
    looked_up = CommandStatus.model_validate_json(rig.ask("/v1/commands/c1").body)
    assert looked_up.state is CommandState.FINISHED
    assert CommandAck.model_validate_json(rig.ask("/v1/commands", "POST", sent).body).duplicate


def test_a_refused_command_is_a_200_with_its_reason(rig: Any):
    answer = rig.ask("/v1/commands", "POST", json.dumps(envelope(channel=99)).encode())
    ack = CommandAck.model_validate_json(answer.body)
    assert (answer.status, ack.accepted, ack.reason) == (200, False, RejectReason.INVALID_ARGUMENTS)


def test_an_unknown_command_is_a_404(rig: Any):
    problem(rig.ask("/v1/commands/nobody"), 404)
    problem(rig.ask("/v1/commands/no.body"), 404)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"{",
        b"\xff\xfe",
        b"[]",
        b"null",
        json.dumps({**envelope(), "shell": "calc"}).encode(),
        json.dumps({**envelope(), "expires_in_s": "60"}).encode(),
        json.dumps({**envelope(), "command": {"kind": "shell", "line": "calc"}}).encode(),
        json.dumps({**envelope(), "command": {"kind": "bot", "command": "stop", "x": 1}}).encode(),
        b'{"command_id":"a","idempotency_key":"a","command":{"kind":"action","name":"x","args":{"a":'
        + b"[" * 5000
        + b"]" * 5000
        + b"}}}",
    ],
)
def test_what_is_no_envelope_is_a_422_that_says_why(rig: Any, body: bytes):
    detail = problem(rig.ask("/v1/commands", "POST", body), 422).detail
    assert detail is not None
    assert detail["problems"]
    assert not rig.surface.run_next(NEVER)


def test_a_422_does_not_repeat_the_values(rig: Any):
    wrong = {**envelope(), "expires_in_s": "s3cret", "a": 1, "b": 1, "c": 1, "d": 1, "e" * 1000: 1}
    answer = rig.ask("/v1/commands", "POST", json.dumps(wrong).encode())
    assert b"s3cret" not in answer.body
    problems = answer.json["detail"]["problems"]
    assert problems[-1] == "and 1 more"
    assert max(len(text) for text in problems) <= 200


# --- what is asked for ----------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/v1/logs?lines=0",
        "/v1/logs?lines=2001",
        "/v1/logs?lines=x",
        "/v1/logs?lines=",
        "/v1/logs?lines",
        "/v1/logs?lines=1&lines=2",
        "/v1/logs?line=1",
        "/v1/logs?lines=%FF",
        "/v1/logs?" + "&".join(f"a{n}=1" for n in range(40)),
        "/v1/memory?top=51",
        "/v1/screenshot?quality=0",
        "/v1/screenshot?quality=101",
        "/v1/screenshot?region=1,2,3",
        "/v1/screenshot?region=0,0,0,5",
        "/v1/status?verbose=1",
        "/v1/health?x=1",
    ],
)
def test_a_query_that_is_not_declared_is_a_422(rig: Any, path: str):
    assert problem(rig.ask(path), 422).detail


@pytest.mark.parametrize("path", ["/", "/v1", "/v1/", "/v1/nothing", "/status", "/v1/status/", "//v1/status/x", "*"])
def test_an_unknown_route_is_a_404(rig: Any, path: str):
    problem(rig.ask(path), 404)


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "WS", "get", "POST"])
def test_another_method_is_a_405_that_names_the_right_one(rig: Any, method: str):
    answer = rig.ask("/v1/status", method)
    problem(answer, 405)
    assert answer.headers["Allow"] == "GET"
    assert rig.ask("/v1/commands").headers["Allow"] == "POST"


def test_a_head_request_gets_no_body(rig: Any):
    answer = rig.raw(b"HEAD /v1/status HTTP/1.1\r\n" + AUTH + b"\r\n")
    assert answer.startswith(b"HTTP/1.1 405 ")
    assert answer.endswith(b"\r\n\r\n")


# --- the token ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        TOKEN,
        "Bearer",
        "Bearer ",
        f"Bearer {TOKEN[:-1]}",
        f"Bearer {TOKEN}x",
        f"Bearer {TOKEN.upper()}",
        f"Basic {TOKEN}",
        "Bearer \xe9",
    ],
)
def test_without_the_token_every_answer_is_the_same(rig: Any, header: str | None):
    headers = {} if header is None else {"Authorization": header}
    answers = [
        rig.ask("/v1/status", headers=headers),
        rig.ask("/v1/nothing", headers=headers),
        rig.ask("/v1/logs?x=1", headers=headers),
        rig.ask("/v1/status", "DELETE", headers=headers),
        rig.ask("/v1/commands", "POST", b"{", headers=headers),
    ]
    assert problem(answers[0], 401).detail is None
    assert {(answer.status, answer.body, answer.headers["WWW-Authenticate"]) for answer in answers} == {
        (401, answers[0].body, "Bearer")
    }


def test_two_authorization_headers_are_refused(rig: Any):
    assert rig.raw(b"GET /v1/version HTTP/1.1\r\n" + AUTH + b"\r\n").startswith(b"HTTP/1.1 200 ")
    assert rig.raw(b"GET /v1/version HTTP/1.1\r\n" + AUTH + AUTH + b"\r\n").startswith(b"HTTP/1.1 401 ")


def test_every_route_but_health_asks_for_the_token(rig: Any):
    for route in AGENT_API_V1:
        path = route.path.replace("{", "").replace("}", "")
        answer = rig.ask(path, route.method, headers={})
        assert answer.status == (200 if route.auth == "none" else 401)


def test_the_token_reaches_no_log_and_no_answer_and_refusals_are_logged_once_a_minute(rig: Any, written: Any):
    for _ in range(5):
        rig.ask("/v1/status", headers={"Authorization": f"Bearer {TOKEN}-wrong"})
    bodies = [rig.ask(path).body for path in ("/v1/status", f"/v1/{TOKEN}", f"/v1/logs?{TOKEN}=1")]
    said = written.text
    assert said.count("api.unauthorized") == 1
    assert TOKEN not in said
    assert TOKEN.encode() not in bodies[0] + bodies[1]
    assert TOKEN not in repr(rig.api) + repr(rig.api._settings)


# --- what is too large or not HTTP ----------------------------------------------------


def test_a_body_over_the_limit_is_a_413_before_it_is_read(make_rig: Any):
    rig = make_rig(ApiLimits(body_bytes=100))
    problem(rig.ask("/v1/commands", "POST", b"x" * 100), 422)
    problem(rig.ask("/v1/commands", "POST", b"x" * 101), 413)
    problem(rig.ask("/v1/commands", "POST", b"x" * 300_000), 413)  # and the client still hears it
    huge = b"POST /v1/commands HTTP/1.1\r\n" + AUTH + b"Content-Length: " + b"9" * 5000 + b"\r\n\r\n"
    with rig.connect() as sock:
        sock.sendall(huge)
        assert sock.recv(4096).startswith(b"HTTP/1.1 413 ")


@pytest.mark.parametrize(
    "head",
    [
        b"GET /v1/health?" + b"x" * 20_000 + b" HTTP/1.1\r\n\r\n",
        b"GET /v1/health HTTP/1.1\r\nX: " + b"x" * 20_000 + b"\r\n\r\n",
        b"GET /v1/health HTTP/1.1\r\n" + b"".join(b"X%d: %s\r\n" % (n, b"x" * 200) for n in range(90)) + b"\r\n",
        b"GET /v1/health HTTP/1.1\r\n" + b"a:b\r\n" * 150 + b"\r\n",
    ],
)
def test_a_head_over_the_limit_is_a_431(rig: Any, head: bytes):
    answer = rig.raw(head)
    assert answer.startswith(b"HTTP/1.1 431 ")
    assert ErrorResponse.model_validate_json(answer.split(b"\r\n\r\n", 1)[1]).code == "head_too_large"


@pytest.mark.parametrize(
    "data",
    [
        b"\r\n\r\n",
        b"nonsense\r\n\r\n",
        b"GET /v1/health\r\n\r\n",
        b"GET /v1/health HTTP/2.0\r\n\r\n",
        b"GET /v1/health FTP/1.1\r\n\r\n",
        b"GET /v1/health HTTP/x\r\n\r\n",
        b"GET /a b HTTP/1.1\r\n\r\n",
        b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03\r\n\r\n",  # a TLS client
        b"POST /v1/commands HTTP/1.1\r\n" + AUTH + b"Content-Length: -5\r\n\r\n",
        b"POST /v1/commands HTTP/1.1\r\n" + AUTH + b"Content-Length: 5\r\nContent-Length: 6\r\n\r\n",
        b"POST /v1/commands HTTP/1.1\r\n" + AUTH + b"Content-Length: five\r\n\r\n",
    ],
)
def test_what_is_not_http_is_a_400_that_quotes_nothing(rig: Any, data: bytes):
    answer = rig.raw(data)
    assert answer.startswith(b"HTTP/1.1 400 ")
    assert b"/v1/" not in answer
    assert rig.ask("/v1/health").status == 200


def test_a_chunked_body_is_refused(rig: Any):
    head = b"POST /v1/commands HTTP/1.1\r\n" + AUTH + b"Transfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n"
    assert rig.raw(head).startswith(b"HTTP/1.1 422 ")


def test_a_client_that_asks_first_is_told_to_send_its_body(rig: Any):
    body = json.dumps(envelope()).encode()
    head = b"POST /v1/commands HTTP/1.1\r\n" + AUTH + b"Expect: 100-continue\r\nContent-Length: %d\r\n\r\n" % len(body)
    with rig.connect() as sock:
        sock.sendall(head)
        assert sock.recv(4096) == b"HTTP/1.1 100 Continue\r\n\r\n"
        sock.sendall(body)
        assert rig.rest(sock).startswith(b"HTTP/1.1 200 ")


def test_a_client_that_leaves_early_disturbs_nobody(rig: Any):
    half = b"POST /v1/commands HTTP/1.1\r\n" + AUTH + b"Content-Length: 50\r\n\r\n{"
    for sent in (b"", b"GET /v1/st", half):
        with rig.connect() as sock:
            sock.sendall(sent)
            sock.shutdown(socket.SHUT_WR)
            rig.rest(sock)
    rig.until(lambda: rig.api.connections == 0)
    assert rig.ask("/v1/health").status == 200
    assert not rig.surface.run_next(NEVER)


# --- when a source fails --------------------------------------------------------------


@pytest.mark.parametrize(
    "error", [ValueError("private words"), OSError("private words"), TimeoutError("private words")]
)
def test_a_failing_source_is_a_500_without_internals_logged_once(make_rig: Any, written: Any, error: Exception):
    def memory(_top: int) -> MemoryResponse:
        raise error

    rig = make_rig(memory=memory)
    answers = [rig.ask("/v1/memory") for _ in range(3)]
    assert problem(answers[-1], 500).detail is None
    assert b"private" not in answers[-1].body
    assert written.text.count("api.request_failed") == 1


def test_the_api_gives_the_surface_only_validated_envelopes(make_rig: Any):
    class Control:
        def __init__(self) -> None:
            self.got: list[CommandEnvelope] = []

        def submit(self, envelope: CommandEnvelope) -> CommandAck:
            self.got.append(envelope)
            return CommandAck(command_id=envelope.command_id, accepted=False, reason=RejectReason.REFUSED)

    control = Control()
    rig = make_rig(control=control)
    stop = {"command_id": "a", "idempotency_key": "b", "command": {"kind": "bot", "command": "stop"}}
    rig.ask("/v1/commands", "POST", b'{"command_id": "../a"}')
    rig.ask("/v1/commands", "POST", json.dumps(stop).encode())
    assert [type(got.command) for got in control.got] == [BotRequest]


def test_every_documented_answer_is_one_the_api_can_build():
    for status, meant in PROBLEMS.items():
        assert ErrorResponse.model_validate_json(ApiError(status).body()).code == meant.code


def test_answers_forbid_caching_and_do_not_name_the_software(rig: Any):
    answer: Callable[[str], str | None] = rig.ask("/v1/version").headers.get
    assert (answer("Cache-Control"), answer("Connection"), answer("Server")) == ("no-store", "close", None)
