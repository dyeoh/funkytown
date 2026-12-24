"""The local API's life: too many clients, slow ones, an address or a token that is missing, and the stop."""

import socket
import socketserver
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any

import conftest
import pytest
from maple_agent.api import ApiLimits, ApiSettings, ApiSources, DebugFiles, LocalApi
from maple_agent.api.client import Client
from maple_agent.api.errors import ApiError
from maple_agent.api.places import ConnectionThreads
from maple_agent.api.server import Listening
from maple_agent.api.throttle import Throttle
from maple_contracts.api.v1 import MemoryResponse
from maple_core.errors import SecretUnavailableError
from maple_core.secrets import SecretResolver
from maple_core.timing import Deadline, FakeClock

WAIT_S = 20.0
HEALTH = b"GET /v1/health HTTP/1.1\r\n$HOST\r\n\r\n"
TOKEN = "test-token-0123456789-0123456789-abcdef"


def test_past_the_limit_a_client_hears_that_there_are_too_many_and_a_place_comes_free(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, connections=2))
    silent = [rig.connect() for _ in range(2)]
    rig.until(lambda: rig.api.connections == 2)
    with rig.connect() as sock:  # it says nothing, so nothing can reset the connection before the answer is read
        answer = rig.rest(sock)
    assert answer.startswith(b"HTTP/1.1 503 ")
    assert b"too many connections" in answer
    assert rig.api.connections == 2  # it cost no thread
    for sock in silent:
        sock.close()
    rig.until(lambda: rig.api.connections == 0)
    assert rig.raw(HEALTH).startswith(b"HTTP/1.1 200 ")


def test_idle_connections_cannot_keep_a_client_out_the_oldest_makes_room(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, pending=2))
    with rig.connect() as oldest, rig.connect() as younger:
        rig.until(lambda: rig.api.connections == 2)
        assert rig.ask("/v1/version").status == 200
        assert ends(oldest)
        rig.send(younger, HEALTH)
        assert rig.rest(younger).startswith(b"HTTP/1.1 200 ")


def test_an_address_takes_a_part_of_the_places_and_another_is_still_served(make_rig: Any):
    # nobody who is let go leaves within the test
    rig = make_rig(ApiLimits(accept_s=0.02, pending=1, leaving=1, read_look_s=WAIT_S, request_s=WAIT_S))
    with rig.connect(), rig.connect():
        rig.until(lambda: rig.api.connections == 2)
        with rig.connect() as refused:
            assert rig.rest(refused).startswith(b"HTTP/1.1 503 ")
        with socket.create_connection(rig.address, WAIT_S, source_address=("127.0.0.2", 0)) as other:
            rig.send(other, HEALTH)
            assert rig.rest(other).startswith(b"HTTP/1.1 200 ")


def test_a_client_with_the_token_keeps_its_place(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, pending=1))
    with rig.stream() as stream:
        for _ in range(3):
            with rig.connect():
                rig.until(lambda: rig.api.connections >= 2)
        rig.rune(1)
        assert rig.read_until(stream, b"\n\n").startswith(b"id: 1\n")


class Socket:
    """A socket that takes and gives what a test says."""

    def __init__(self, takes: int = 0) -> None:
        self.takes = takes
        self.read = 0
        self.closed = threading.Event()

    def settimeout(self, _seconds: float) -> None: ...

    def shutdown(self, _how: int) -> None: ...

    def send(self, data: Any) -> int:
        return min(self.takes, len(data))

    def recv_into(self, buffer: Any) -> int:
        self.read += len(buffer)
        return len(buffer)

    def close(self) -> None:
        self.closed.set()
        raise OSError("closing failed")


def client_of(sock: Socket, limits: ApiLimits) -> Client:
    return Client(sock, limits, FakeClock(), threading.Event(), threading.Event())  # type: ignore[arg-type]


def test_a_socket_that_takes_nothing_is_given_up():
    with pytest.raises(BrokenPipeError):
        client_of(Socket(takes=0), ApiLimits()).send(b"x")


def test_a_refused_client_that_never_stops_sending_is_read_up_to_a_limit():
    sock = Socket(takes=100_000)
    client_of(sock, ApiLimits(linger_bytes=300_000)).refuse(ApiError(404))
    assert 300_000 <= sock.read <= 400_000


def test_whatever_fails_a_place_comes_back_and_the_log_stays_short(written: Any):
    def serve(_visitor: object) -> None:
        raise ValueError("unexpected")

    threads = ConnectionThreads(ApiLimits(connections=1, close_s=WAIT_S), Throttle(FakeClock()))
    for _ in range(5):
        assert threads.start(Socket(), "a", serve)  # type: ignore[arg-type]  # its close fails too
        assert threads.close(Deadline.after(WAIT_S)) == 0
    assert written.text.count("api.connection_failed") == 1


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
    folder = big_file(rig)
    with rig.connect() as sock:
        rig.send(sock, b"GET /v1/debug/files/debug/big/big.log HTTP/1.1\r\n$HOST\r\n$AUTH\r\n\r\n")
        assert rig.read_until(sock, b"\r\n\r\n").startswith(b"HTTP/1.1 200 ")
        rig.until(lambda: rig.api.connections == 0)
    (folder / "big.log").unlink()  # and the file is closed: Windows would refuse otherwise


def big_file(rig: Any) -> Path:
    folder: Path = rig.folder / "debug" / "big"
    folder.mkdir(parents=True)
    with (folder / "big.log").open("wb") as file:
        file.truncate(64 * 1024 * 1024)  # more than the sockets' buffers hold
    return folder


def test_a_file_that_takes_too_long_is_cut_off(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, transfer_s=1e-9))
    big_file(rig)
    answer = rig.raw(b"GET /v1/debug/files/debug/big/big.log HTTP/1.1\r\n$HOST\r\n$AUTH\r\n\r\n")
    assert b"Content-Length: 67108864\r\n" in answer
    assert len(answer) < 1_000_000


def test_a_taken_port_is_tried_again_and_the_agent_goes_on(make_rig: Any, written: Any):
    rig = make_rig()
    first: LocalApi = rig.api
    limits = ApiLimits(accept_s=0.02, retry_s=0.05)
    settings = ApiSettings(port=rig.address[1], token="env:API")
    store = conftest.Store(TOKEN)
    second = LocalApi(settings, SecretResolver([store]), rig_sources(rig), limits)
    second.start()
    rig.until(lambda: store.asked >= 4)  # three attempts have failed
    assert second.address is None
    assert written.text.count("api.not_listening") == 1
    assert first.close()
    assert second.wait_listening(WAIT_S)
    assert second.address == ("127.0.0.1", settings.port)
    assert second.close()


def rig_sources(rig: Any) -> Any:
    return ApiSources(rig.surface, None, rig.logs, rig.frames, DebugFiles({}), list)  # type: ignore[arg-type]


def test_without_a_usable_token_nothing_is_served_until_there_is_one(make_rig: Any, written: Any):
    store = conftest.Store(None)
    store.refuses = True
    rig = make_rig(store=store)
    rig.until(lambda: store.asked >= 3)
    assert rig.api.address is None
    store.token = "too-short"
    asked = store.asked
    rig.until(lambda: store.asked >= asked + 3)
    assert rig.api.address is None
    not_stored, unusable = written.lines  # one for each reason
    assert "'token_not_stored', 'detail': 'PermissionError 13'" in not_stored
    assert "'token_unusable', 'detail': 'UnusableTokenError'" in unusable
    assert store.written == []  # a weak token is not replaced
    store.token = TOKEN
    assert rig.api.wait_listening(WAIT_S)
    assert rig.ask("/v1/version").status == 200


def test_the_text_of_a_stores_error_is_not_logged(make_rig: Any, monkeypatch: pytest.MonkeyPatch, written: Any):
    def fail(_store: object, _name: str) -> str:
        raise SecretUnavailableError("half-of-the-secret")

    store = conftest.Store(None)
    monkeypatch.setattr(conftest.Store, "get", fail)
    rig = make_rig(store=store)
    rig.until(lambda: "SecretUnavailableError" in written.text)
    assert not [line for line in written.lines if "half-of-the-secret" in line.split("Traceback")[0]]


def test_an_address_others_can_reach_is_warned_about(written: Any):
    class Reachable(IPv4Address):
        is_loopback = False  # type: ignore[assignment]

    store = SecretResolver([conftest.Store(TOKEN)])
    settings = ApiSettings.model_construct(bind_host=Reachable("127.0.0.1"), port=0, token="env:API")
    api = LocalApi(settings, store, None)  # type: ignore[arg-type]
    api.start()
    assert api.wait_listening(WAIT_S)
    assert api.close()
    assert "api.unencrypted" in written.text


def test_a_stop_that_comes_before_the_listening_leaves_no_trace(written: Any):
    api = LocalApi(ApiSettings(), SecretResolver([]), None)  # type: ignore[arg-type]
    assert api.close()
    listening = Listening.__new__(Listening)
    listening.socket = socket.create_server(("127.0.0.1", 0))
    api._accept(listening)
    assert listening.socket.fileno() == -1
    assert not api.wait_listening(0)
    assert written.lines == []


def test_a_token_read_that_hangs_leaves_the_open_connections_their_time(make_rig: Any, monkeypatch: pytest.MonkeyPatch):
    asked, answer_now, reading, read_on = (threading.Event() for _ in range(4))

    def memory(_top: int) -> MemoryResponse:
        asked.set()
        answer_now.wait(WAIT_S)
        return MemoryResponse(memory=None, processes=[])

    def hang(_store: object, _name: str) -> str:
        reading.set()
        read_on.wait(WAIT_S)
        return TOKEN

    def break_down(_server: Listening) -> None:
        raise ValueError("the selector is gone")

    rig = make_rig(ApiLimits(accept_s=0.02, retry_s=0.05, close_s=1.0), memory=memory)
    with ThreadPoolExecutor(1) as pool:
        answer = pool.submit(rig.ask, "/v1/memory")
        assert asked.wait(WAIT_S)
        monkeypatch.setattr(conftest.Store, "get", hang)
        monkeypatch.setattr(Listening, "handle_request", break_down)
        assert reading.wait(WAIT_S)
        joins: list[bool] = []
        close = rig.api._connections.close

        def noted(deadline: Deadline) -> int:
            joins.append(deadline.remaining() > 0)
            answer_now.set()
            return close(deadline)

        monkeypatch.setattr(rig.api._connections, "close", noted)
        assert not rig.api.close()  # the listening thread is stuck in the store
        assert joins == [True]
        assert answer.result(WAIT_S).status == 200
        read_on.set()
    rig.until(lambda: not rig.api._thread.is_alive())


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
    with ThreadPoolExecutor(1) as pool:
        closed = pool.submit(rig.api.close)
        assert rig.api._stopping.wait(WAIT_S)
        answer_now.set()
        assert closed.result(WAIT_S)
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
        rig.send(sock, b"GET /v1/memory HTTP/1.1\r\n$HOST\r\n$AUTH\r\n\r\n")
        assert asked.wait(WAIT_S)
        assert not rig.api.close()
        assert "api.threads_left" in written.text
        assert all(thread.daemon for thread in api_threads())
        let_go.set()
    rig.until(lambda: rig.api.connections == 0)


def test_closing_what_never_started_is_harmless(make_rig: Any):
    api = LocalApi(ApiSettings(), SecretResolver([]), rig_sources(make_rig()))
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
