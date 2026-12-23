"""The local API's life: too many clients, slow ones, an address or a token that is missing, and the stop."""

import socket
import socketserver
import threading
from collections.abc import Callable
from typing import Any

import pytest
from maple_agent.api import ApiLimits, ApiSettings, LocalApi
from maple_agent.api.server import Listening
from maple_contracts.api.v1 import MemoryResponse
from maple_core.secrets import EnvStore, SecretResolver

WAIT_S = 20.0
HEALTH = b"GET /v1/health HTTP/1.1\r\n\r\n"


def test_past_the_limit_a_client_hears_that_there_are_too_many_and_a_place_comes_free(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, connections=2))
    silent = [rig.connect() for _ in range(2)]
    rig.until(lambda: rig.api.connections == 2)
    answer = rig.raw(HEALTH)
    assert answer.startswith(b"HTTP/1.1 503 ")
    assert b"too many connections" in answer
    for sock in silent:
        sock.close()
    rig.until(lambda: rig.api.connections == 0)
    assert rig.raw(HEALTH).startswith(b"HTTP/1.1 200 ")


def test_far_past_the_limit_a_connection_is_closed_and_the_threads_stay_few(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, connections=1, refusals=1, linger_s=WAIT_S))
    with rig.connect():
        rig.until(lambda: rig.api.connections == 1)
        with rig.connect() as refused:  # it stays open, so its thread waits for it to stop sending
            rig.until(lambda: rig.api.connections == 2)
            assert all(closed_at_once(rig) for _ in range(5))
            assert rig.api.connections == 2
            assert rig.rest(refused).startswith(b"HTTP/1.1 503 ")


def closed_at_once(rig: Any) -> bool:
    with rig.connect() as sock:
        return ends(sock)


def ends(sock: socket.socket) -> bool:
    try:
        return sock.recv(1) == b""
    except ConnectionError:
        return True


@pytest.mark.parametrize("sent", [b"", b"GET /v1/health HTTP/1.1\r\nX: "])
def test_a_silent_client_is_let_go_and_others_are_served_meanwhile(make_rig: Any, sent: bytes):
    rig = make_rig(ApiLimits(accept_s=0.02, request_s=0.3))
    with rig.connect() as sock:
        sock.sendall(sent)
        assert rig.ask("/v1/health").status == 200
        assert ends(sock)
    rig.until(lambda: rig.api.connections == 0)


def test_a_client_that_trickles_its_request_gains_no_time(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, request_s=0.3))
    stop = threading.Event()
    with rig.connect() as sock:

        def trickle() -> None:
            while not stop.wait(0.05):
                try:
                    sock.sendall(b"X")
                except OSError:
                    return

        sender = threading.Thread(target=trickle, daemon=True)
        sender.start()
        assert ends(sock)
        stop.set()
        sender.join(WAIT_S)


def test_a_client_that_does_not_take_its_answer_is_let_go(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, send_s=0.2))
    folder = rig.folder / "debug" / "big"
    folder.mkdir(parents=True)
    with (folder / "big.log").open("wb") as file:
        file.truncate(64 * 1024 * 1024)  # more than the sockets' buffers hold
    with rig.connect() as sock:
        token = "test-token-0123456789-0123456789-abcdef"
        sock.sendall(
            f"GET /v1/debug/files/debug/big/big.log HTTP/1.1\r\nAuthorization: Bearer {token}\r\n\r\n".encode()
        )
        assert sock.recv(16).startswith(b"HTTP/1.1 200 ")
        rig.until(lambda: rig.api.connections == 0)
    (folder / "big.log").unlink()  # and the file is closed: Windows would refuse otherwise


def test_a_taken_port_is_tried_again_and_the_agent_goes_on(make_rig: Any, written: Any):
    rig = make_rig()
    first: LocalApi = rig.api
    limits = ApiLimits(accept_s=0.02, retry_s=0.05)
    settings = ApiSettings(port=rig.address[1], token="env:API")
    second = LocalApi(settings, first._secrets, rig_sources(rig), limits)
    second.start()
    assert not second.wait_listening(0.5)  # several attempts
    assert written.text.count("api.not_listening") == 1
    assert first.close()
    assert second.wait_listening(WAIT_S)
    assert second.address == ("127.0.0.1", settings.port)
    assert second.close()


def rig_sources(rig: Any) -> Any:
    from maple_agent.api import ApiSources, DebugFiles

    return ApiSources(rig.surface, None, rig.logs, rig.frames, DebugFiles({}), list)  # type: ignore[arg-type]


def test_without_a_usable_token_nothing_is_served_until_there_is_one(make_rig: Any, written: Any):
    environ: dict[str, str] = {}
    rig = make_rig(environ=environ)
    assert not rig.api.wait_listening(0.2)
    assert rig.api.address is None
    environ["API"] = "too-short"
    assert not rig.api.wait_listening(0.2)
    said = written.text
    assert "no_usable_token" in said
    assert "too-short" not in said
    environ["API"] = "test-token-0123456789-0123456789-abcdef"
    assert rig.api.wait_listening(WAIT_S)
    assert rig.ask("/v1/version").status == 200


def test_a_stop_ends_streams_and_silent_clients_and_frees_the_port(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, look_s=0.02))
    port = rig.address[1]
    before = api_threads()
    assert before
    with rig.stream() as stream, rig.connect() as silent:
        rig.until(lambda: rig.api.connections == 2)
        rig.rune(1)
        assert rig.api.close()
        assert (rig.listeners, rig.api.connections, rig.api.address) == (0, 0, None)
        assert b"id: 1\n" in rig.rest(stream)
        assert ends(silent)
    assert not any(thread.is_alive() for thread in before)
    socket.create_server(("127.0.0.1", port)).close()
    assert rig.api.close()  # twice is harmless


def api_threads() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name.startswith("api-")]


def test_a_stop_lets_an_answer_finish(make_rig: Any):
    asked, answer_now = threading.Event(), threading.Event()

    def memory(_top: int) -> MemoryResponse:
        asked.set()
        answer_now.wait(WAIT_S)
        return MemoryResponse(memory=None, processes=[])

    rig = make_rig(memory=memory)
    answers: list[int] = []
    client = threading.Thread(target=lambda: answers.append(rig.ask("/v1/memory").status), daemon=True)
    client.start()
    assert asked.wait(WAIT_S)
    threading.Timer(0.1, answer_now.set).start()
    assert rig.api.close()
    client.join(WAIT_S)
    assert answers == [200]


def test_a_source_that_hangs_does_not_hold_up_the_stop_and_its_thread_is_a_daemon(make_rig: Any, written: Any):
    asked, let_go = threading.Event(), threading.Event()

    def memory(_top: int) -> MemoryResponse:
        asked.set()
        let_go.wait(WAIT_S)
        return MemoryResponse(memory=None, processes=[])

    rig = make_rig(ApiLimits(accept_s=0.02, close_s=0.3), memory=memory)
    with rig.connect() as sock:
        token = "test-token-0123456789-0123456789-abcdef"
        sock.sendall(f"GET /v1/memory HTTP/1.1\r\nAuthorization: Bearer {token}\r\n\r\n".encode())
        assert asked.wait(WAIT_S)
        assert not rig.api.close()
        assert "api.threads_left" in written.text
        assert all(thread.daemon for thread in api_threads())
        let_go.set()
    rig.until(lambda: rig.api.connections == 0)


def test_closing_what_never_started_is_harmless(make_rig: Any):
    api = LocalApi(ApiSettings(), SecretResolver([EnvStore({})]), rig_sources(make_rig()))
    assert api.close()


def test_when_the_system_gives_no_thread_the_connection_is_closed_and_the_place_kept(
    rig: Any, monkeypatch: pytest.MonkeyPatch, written: Any
):
    start: Callable[[threading.Thread], None] = threading.Thread.start

    def refuse(thread: threading.Thread) -> None:
        if thread.name == "api-connection":
            raise RuntimeError("can't start new thread")
        start(thread)

    monkeypatch.setattr(threading.Thread, "start", refuse)
    for _ in range(40):  # more than there are places
        with rig.connect() as sock:
            assert ends(sock)
    monkeypatch.undo()
    assert written.text.count("api.connection_failed") == 1
    assert rig.api.connections == 0
    assert rig.ask("/v1/health").status == 200


def test_listening_that_breaks_down_begins_again(rig: Any, written: Any, monkeypatch: pytest.MonkeyPatch):
    broken = [ValueError("the selector is gone")]

    def handle(server: Listening) -> None:
        if broken:
            raise broken.pop()
        socketserver.TCPServer.handle_request(server)

    monkeypatch.setattr(Listening, "handle_request", handle)
    rig.until(lambda: "api.listening {" in written.text)  # the second time: the first was before ``written``
    assert "api.listening_failed" in written.lines[0]
    assert rig.ask("/v1/health").status == 200
