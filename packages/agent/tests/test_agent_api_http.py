"""The local API over real HTTP: every route, every answer, the token and the limits of a request."""

import http.client
import json
import logging
import socket
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from conftest import Store, any_free_port
from maple_agent.api import ApiLimits, ApiSettings, LocalApi, OpenFile
from maple_agent.api.errors import ApiError
from maple_agent.api.head import MAX_HEADERS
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
from maple_core.secrets import SecretResolver
from maple_core.timing import NEVER

TOKEN = "test-token-0123456789-0123456789-abcdef"
WAIT_S = 20.0
AUTH = b"$HOST\r\n$AUTH\r\n"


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
    try:
        for number in range(150):
            logger.warning("line %d", number, extra={"number": number, "lost": float("nan")})
        logger.log(25, "a level of its own \udc80")
    finally:
        logger.removeHandler(ring)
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
    problem(rig.ask("/v1/screenshot?region=99999,99999,99999,99999"), 422)
    problem(rig.ask("/v1/screenshot?region=0,0,100000,1"), 422)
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
    assert rig.ask("/v1/memory?top=3").status == 200
    assert asked == [15, 3]


def test_a_file_of_the_listing_is_sent_whole(rig: Any):
    folder = rig.folder / "debug" / "rolling"
    folder.mkdir(parents=True)
    content = bytes(range(256)) * 1000  # more than one block
    (folder / "shot-1.png").write_bytes(content)
    assert rig.ask("/v1/debug/files").json["folders"] == {"debug/rolling": ["shot-1.png"]}
    answer = rig.ask("/v1/debug/files/debug/rolling/shot-1.png")
    assert (answer.status, answer.headers["Content-Type"]) == (200, "application/octet-stream")
    assert answer.body == content


def test_a_file_cut_short_while_it_is_sent_ends_the_connection_and_is_closed(make_rig: Any):
    path = make_rig().folder / "short.log"
    path.write_bytes(b"abcd")
    file = path.open("rb")

    class Files:
        def open(self, **_segments: str) -> OpenFile:
            return OpenFile(file, 10)

    rig = make_rig(files=Files())
    answer = rig.raw(b"GET /v1/debug/files/a/b/c.log HTTP/1.1\r\n" + AUTH + b"\r\n")
    assert b"Content-Length: 10\r\n" in answer
    assert answer.endswith(b"\r\n\r\nabcd")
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
        f"bearer {TOKEN}",
        f"Bearer\t{TOKEN}",
        f"Bearer {TOKEN}\t",
        f"Bearer {TOKEN} ",
        f"Bearer {TOKEN} x",
        f"Bearer \xa0{TOKEN}",
        f"Bearer {TOKEN}\xa0",
        f"Bearer {TOKEN}=",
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
    assert rig.raw(b"GET /v1/version HTTP/1.1\r\n" + AUTH + b"$AUTH\r\n\r\n").startswith(b"HTTP/1.1 401 ")


def test_more_than_one_space_before_the_token_is_fine(rig: Any):
    assert rig.ask("/v1/version", headers={"Authorization": f"Bearer   {TOKEN}"}).status == 200


def test_a_head_request_without_the_token_is_a_401_without_a_body(rig: Any):
    answer = rig.raw(b"HEAD /v1/status HTTP/1.1\r\n$HOST\r\n\r\n")
    assert answer.startswith(b"HTTP/1.1 401 ")
    assert answer.endswith(b"\r\n\r\n")


def test_every_route_but_health_asks_for_the_token(rig: Any):
    for route in AGENT_API_V1:
        path = route.path.replace("{", "").replace("}", "")
        answer = rig.ask(path, route.method, b"{}" if route.request else None, headers={})
        assert answer.status == (200 if route.auth == "none" else 401)


def test_the_token_reaches_no_log_and_no_answer_and_refusals_are_logged_once_a_minute(rig: Any, written: Any):
    for _ in range(5):
        rig.ask("/v1/status", headers={"Authorization": f"Bearer {TOKEN}-wrong"})
    as_a_key = json.dumps({**envelope(), TOKEN: 1}).encode()
    nested = json.dumps({**envelope(), "command": {"kind": "action", "name": "x", "args": {f"{TOKEN}!": 1}}}).encode()
    as_a_kind = json.dumps({**envelope(), "command": {"kind": TOKEN}}).encode()
    refused = [
        rig.ask(path) for path in ("/v1/status", f"/v1/{TOKEN}", f"/v1/logs?{TOKEN}=1", f"/v1/logs?lines={TOKEN}")
    ]
    refused += [rig.ask("/v1/commands", "POST", body) for body in (as_a_key, nested, as_a_kind)]
    said = written.text
    assert said.count("api.unauthorized") == 1
    assert TOKEN not in said
    assert [answer.status for answer in refused] == [503, 404, 422, 422, 422, 422, 422]
    assert not [answer for answer in refused if TOKEN.encode() in answer.body]
    assert TOKEN not in repr(rig.api) + repr(rig.api._settings)


# --- what is too large or not HTTP ----------------------------------------------------


def test_a_body_over_the_limit_is_a_413_before_it_is_read(make_rig: Any):
    rig = make_rig(ApiLimits(body_bytes=100))
    problem(rig.ask("/v1/commands", "POST", b"x" * 100), 422)
    problem(rig.ask("/v1/commands", "POST", b"x" * 101), 413)
    problem(rig.ask("/v1/commands", "POST", b"x" * 200_000), 413)  # and the client still hears it
    huge = b"POST /v1/commands HTTP/1.1\r\n" + AUTH + b"Content-Type: application/json\r\nContent-Length: "
    assert rig.raw(huge + b"9" * 5000 + b"\r\n\r\n").startswith(b"HTTP/1.1 413 ")
    assert rig.raw(huge + b"0" * 5000 + b"2\r\n\r\n{}").startswith(b"HTTP/1.1 422 ")  # two, written long


@pytest.mark.parametrize(
    "head",
    [
        b"GET /v1/health?" + b"x" * 20_000 + b" HTTP/1.1\r\n\r\n",
        b"GET /v1/health HTTP/1.1\r\nX: " + b"x" * 20_000 + b"\r\n\r\n",
        b"GET /v1/health HTTP/1.1\r\n" + b"".join(b"X%d: %s\r\n" % (n, b"x" * 200) for n in range(90)) + b"\r\n",
        b"GET /v1/health HTTP/1.1\r\n" + b"a:b\r\n" * (MAX_HEADERS + 1) + b"\r\n",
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
        b"POST /v1/commands HTTP/1.1\r\n" + AUTH + b"Transfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n",
        b"GET /v1/version HTTP/1.1\r\n" + AUTH + b"Transfer-Encoding: chunked\r\n\r\n",
        b"GET /v1/version HTTP/1.1\r\n" + AUTH + b"Content-Length: x\r\n\r\n",
        b"GET /v1/version HTTP/1.1\r\n" + AUTH + b"Content-Length: 2\r\n\r\n{}",
        b"GET /v1/health HTTP/1.2\r\n$HOST\r\n\r\n",
        b"GET /v1/health HTTP/1.1\r\n\r\n",  # no Host
        b"GET /v1/health HTTP/1.1\r\n$HOST\r\n$HOST\r\n\r\n",
        b"GET /v1/health HTTP/1.1\r\n$HOST\r\nX: a\rY: b\r\n\r\n",
        b"GET /v1/health\r HTTP/1.1\r\n$HOST\r\n\r\n",
        b"GET /v1/health HTTP/1.1\r\n$HOST\r\nX: a\r\n folded\r\n\r\n",
        b"GET /v1/health HTTP/1.1\r\n$HOST\r\nno colon\r\n\r\n",
        b"GET /v1/health HTTP/1.1\r\nHost : a\r\n\r\n",
    ],
)
def test_what_is_not_http_is_a_400_that_quotes_nothing(rig: Any, data: bytes):
    answer = rig.raw(data)
    assert answer.startswith(b"HTTP/1.1 400 ")
    assert b"/v1/" not in answer
    assert rig.ask("/v1/health").status == 200


def test_a_client_that_asks_first_is_told_to_send_its_body(rig: Any):
    body = json.dumps(envelope()).encode()
    with rig.connect() as sock:
        rig.send(sock, posting(b"Expect: 100-Continue\r\n", len(body)))
        assert rig.read_until(sock, b"\r\n\r\n") == b"HTTP/1.1 100 Continue\r\n\r\n"
        sock.sendall(body)
        assert rig.rest(sock).startswith(b"HTTP/1.1 200 ")


def posting(headers: bytes, length: int, version: bytes = b"1.1") -> bytes:
    """The head of a command."""
    head = b"POST /v1/commands HTTP/" + version + b"\r\n" + AUTH + b"Content-Type: application/json\r\n" + headers
    return head + b"Content-Length: %d\r\n\r\n" % length


@pytest.mark.parametrize(
    "head",
    [
        posting(b"Expect: 200-ok\r\n", 2),
        posting(b"Expect: 100-continue, x\r\n", 2),
        posting(b"Expect: 100-continue\r\nExpect: 100-continue\r\n", 2),
        posting(b"Expect: 100-continue\r\n", 0),
        posting(b"Expect: 100-continue\r\n", 2, version=b"1.0"),
        b"GET /v1/version HTTP/1.1\r\n" + AUTH + b"Expect: 100-continue\r\n\r\n",
    ],
)
def test_any_other_expectation_is_a_417(rig: Any, head: bytes):
    assert rig.raw(head).startswith(b"HTTP/1.1 417 ")


def test_a_body_that_is_large_is_refused_before_it_is_asked_for(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, body_bytes=100))
    assert rig.raw(posting(b"Expect: 100-continue\r\n", 101)).startswith(b"HTTP/1.1 413 ")


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        ("application/json", 200),
        ("Application/JSON; charset=UTF-8", 200),
        ("text/plain", 415),
        ("application/x-www-form-urlencoded", 415),
        ("application/json; charset=latin-1", 415),
        ("application/json-seq", 415),
        ("", 415),
    ],
)
def test_a_command_says_that_it_is_json(rig: Any, kind: str, status: int):
    headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": kind}
    assert rig.ask("/v1/commands", "POST", json.dumps(envelope()).encode(), headers).status == status


def test_a_request_from_a_web_page_is_refused(rig: Any):
    for origin in ("http://evil.example", "null", ""):
        problem(rig.ask("/v1/health", headers={"Origin": origin}), 403)
    for site in ("cross-site", "same-origin", "none", ""):  # a browser sends it without an Origin too
        problem(rig.ask("/v1/health", headers={"Sec-Fetch-Site": site}), 403)
        problem(rig.ask("/v1/version", headers={"sec-fetch-site": site, "Authorization": f"Bearer {TOKEN}"}), 403)


def test_only_the_address_it_listens_on_is_answered(rig: Any):
    port = rig.address[1]
    for host in (f"127.0.0.1:{port}", f"localhost:{port}", f"LOCALHOST:{port}"):
        assert rig.ask("/v1/health", headers={"Host": host}).status == 200
    for host in ("127.0.0.1", f"127.0.0.1:{port + 1}", f"evil.example:{port}", f"localhost.evil.example:{port}", ""):
        problem(rig.ask("/v1/health", headers={"Host": host}), 421)


def test_a_name_from_the_settings_is_answered_with_or_without_the_port():
    names = ApiSettings.model_validate({"allowed_hosts": ["My-PC.nord"]}).allowed_hosts
    api = LocalApi(any_free_port(names), SecretResolver([Store(TOKEN)]), None)  # type: ignore[arg-type]
    api.start()
    try:
        assert api.wait_listening(WAIT_S)
        assert api.address is not None
        port = api.address[1]
        assert [asked(api.address, host) for host in ("my-pc.nord", f"my-pc.nord:{port}", f"MY-PC.Nord:{port}")] == [
            (200, b"")
        ] * 3
        for host in (
            f"my-pc.nord:{port + 1}",
            "my-pc.nord:",
            "other.nord",
            f"other.nord:{port}",
            "x.my-pc.nord",
            "nord",
        ):
            status, body = asked(api.address, host)
            assert status == 421
            assert b"my-pc" not in body
        assert asked(api.address, f"127.0.0.1:{port}")[0] == 200
    finally:
        assert api.close()


def asked(address: tuple[str, int], host: str) -> tuple[int, bytes]:
    """The answer to a probe that calls the server ``host``."""
    connection = http.client.HTTPConnection(*address, timeout=WAIT_S)
    try:
        connection.request("GET", "/v1/health", headers={"Host": host})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_http_1_0_needs_no_host(rig: Any):
    assert rig.raw(b"GET /v1/health HTTP/1.0\r\n\r\n").startswith(b"HTTP/1.1 200 ")


def test_a_client_that_leaves_early_disturbs_nobody(rig: Any):
    half = b"POST /v1/commands HTTP/1.1\r\n" + AUTH + b"Content-Type: application/json\r\nContent-Length: 50\r\n\r\n{"
    for sent in (b"", b"GET /v1/st", b"GET /v1/status HTTP/1.1\r\n$HOST\r\n", half):
        with rig.connect() as sock:
            rig.send(sock, sent)
            sock.shutdown(socket.SHUT_WR)
            rig.rest(sock)
    rig.until(lambda: rig.api.connections == 0)
    assert rig.ask("/v1/health").status == 200
    assert not rig.surface.run_next(NEVER)


# --- heavy pages ----------------------------------------------------------------------


def test_heavy_pages_are_made_two_at_a_time_and_the_rest_is_still_served(make_rig: Any):
    inside, let_go = threading.Semaphore(0), threading.Event()

    def memory(_top: int) -> MemoryResponse:
        inside.release()
        assert let_go.wait(WAIT_S)
        return MemoryResponse(memory=None, processes=[])

    rig = make_rig(ApiLimits(accept_s=0.02, heavy_wait_s=0.05), memory=memory)
    with ThreadPoolExecutor(2) as pool:
        busy = [pool.submit(rig.ask, "/v1/memory") for _ in range(2)]
        try:
            assert all(inside.acquire(timeout=WAIT_S) for _ in range(2))
            for path in ("/v1/logs", "/v1/screenshot", "/v1/minimap", "/v1/memory", "/v1/debug/files"):
                assert "at once" in str(problem(rig.ask(path), 503).detail)
            assert rig.ask("/v1/version").status == 200
            command = rig.ask("/v1/commands", "POST", json.dumps(envelope()).encode())
            assert command.json["accepted"]
        finally:
            let_go.set()
        assert [asked.result(WAIT_S).status for asked in busy] == [200, 200]
    assert rig.ask("/v1/logs").status == 200


def test_a_log_source_that_gives_too_much_is_cut(rig: Any):
    record = {"ts": datetime.now(UTC), "level": "info", "logger": "a", "fields": {}}
    rig.logs.tail = lambda _lines: [{**record, "event": str(number)} for number in range(600)]
    lines = rig.ask("/v1/logs?lines=550").json["lines"]
    assert [line["event"] for line in lines] == [str(number) for number in range(50, 600)]


def test_no_text_in_a_record_can_spoil_the_page(rig: Any):
    bad = "\udc80"
    fields = {bad: [bad, {bad: (bad, 1)}], "path": Path("a"), "deep": deep(20)}
    rig.logs.records = [{"ts": datetime.now(UTC), "level": "info", "event": bad, "logger": bad, "fields": fields}]
    line = rig.ask("/v1/logs").json["lines"][0]
    assert (line["event"], line["logger"]) == ("?", "?")
    assert line["fields"]["?"] == ["?", {"?": ["?", 1]}]
    assert line["fields"]["path"] == "a"


def deep(levels: int) -> Any:
    value: Any = "end"
    for _ in range(levels):
        value = [value]
    return value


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
