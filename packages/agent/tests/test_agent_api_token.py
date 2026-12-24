"""The API token's life: made once, never replaced in silence, taken anew by a running agent, and named nowhere."""

import logging
import math
import re
import socket
import sys
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
import structlog
from conftest import Store
from maple_agent.api import ApiLimits, auth, tokens
from maple_agent.api.auth import TokenGate
from maple_agent.api.client import Client
from maple_agent.api.server import Listening
from maple_agent.api.throttle import Throttle
from maple_agent.api.tokens import (
    MIN_TOKEN_LENGTH,
    NOT_STORED,
    TOKEN_PATTERN,
    UNREADABLE,
    UNUSABLE,
    TokenError,
    ensure_token,
    fingerprint,
    new_token,
)
from maple_core.logging import RingBufferHandler
from maple_core.secrets import DpapiFileStore, EnvStore, SecretResolver
from maple_core.timing import Deadline, FakeClock

WAIT_S = 20.0
OLD = "test-token-0123456789-0123456789-abcdef"
NEW = "another-token-0123456789-0123456789-abc"
WRONG = "wrong-token-0123456789-0123456789-abcde"
REREAD_S = ApiLimits().token_reread_s


def answer(rig: Any, token: str, path: str = "/v1/version") -> int:
    return rig.ask(path, headers={"Authorization": f"Bearer {token}"}).status


# --- the first token ------------------------------------------------------------------


def test_without_a_token_one_is_made_and_the_next_start_uses_it(make_rig: Any, written: Any):
    store = Store(None)
    first = make_rig(store=store)
    assert first.api.wait_listening(WAIT_S)
    [made] = store.written
    assert len(made) == 43
    assert len(made) >= MIN_TOKEN_LENGTH
    assert TOKEN_PATTERN.fullmatch(made)
    assert answer(first, made) == 200
    second = make_rig(store=store)
    assert second.api.wait_listening(WAIT_S)
    assert answer(second, made) == 200
    assert store.written == [made]
    assert [line for line in written.lines if "api.token_created" in line and fingerprint(made) in line]
    assert written.text.count("api.token_created") == 1
    assert made not in written.text


def test_agents_that_start_together_use_one_token(tmp_path: Path):
    """Each with a resolver of its own, so that only the lock file is between them. Processes: the tests of core."""

    class Locked(Store):
        def lock_file(self, name: str) -> Path | None:
            return tmp_path / f"{name}.lock"

    store = Locked(None)
    together = threading.Barrier(8)

    def start(_number: int) -> str:
        together.wait(WAIT_S)
        return ensure_token(SecretResolver([store]), "env:API")

    with ThreadPoolExecutor(8) as pool:
        used = set(pool.map(start, range(8)))
    assert [*used] == store.written


def test_a_token_that_cannot_be_read_is_left_alone_and_the_api_stays_off(make_rig: Any, written: Any):
    store = Store(OLD)
    store.error = OSError(5, "half-of-the-secret")
    rig = make_rig(store=store)
    rig.until(lambda: store.asked >= 3)
    assert rig.api.address is None
    assert (store.token, store.written) == (OLD, [])
    [line] = written.lines
    assert "api.not_listening {'reason': 'token_unreadable', 'detail': 'OSError 5'" in line
    assert "half-of-the-secret" not in written.text
    store.error = None
    assert rig.api.wait_listening(WAIT_S)
    assert answer(rig, OLD) == 200


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_a_damaged_file_is_left_as_it_is(tmp_path: Path):
    secrets = SecretResolver([DpapiFileStore(tmp_path)])
    token = ensure_token(secrets, "dpapi:api")
    assert ensure_token(secrets, "dpapi:api") == token
    path = tmp_path / "api.bin"
    damaged = path.read_bytes()[:-10]
    path.write_bytes(damaged)
    with pytest.raises(TokenError, match=f"{UNREADABLE}: SecretUnavailableError"):
        ensure_token(secrets, "dpapi:api")
    assert path.read_bytes() == damaged
    assert ensure_token(secrets, "dpapi:other") != token
    assert new_token(secrets, "dpapi:api") == ensure_token(secrets, "dpapi:api")  # somebody asked for it


def test_a_store_that_forgets_what_it_was_given_is_noticed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(Store, "set", lambda _store, _name, _value: None)
    for call, held in ((ensure_token, None), (new_token, OLD)):
        with pytest.raises(TokenError) as raised:
            call(SecretResolver([Store(held)]), "env:API")
        assert raised.value.reason == NOT_STORED


def test_a_token_in_the_environment_is_used_and_never_written():
    assert ensure_token(SecretResolver([EnvStore({"API": OLD})]), "env:API") == OLD
    for call, held in ((ensure_token, {}), (new_token, {"API": OLD})):
        with pytest.raises(TokenError, match=f"{NOT_STORED}: the environment is read-only"):
            call(SecretResolver([EnvStore(held)]), "env:API")


@pytest.mark.parametrize(("appears", "reason"), [(OSError(5, "half-of-the-secret"), UNREADABLE), ("short", UNUSABLE)])
def test_what_appears_while_the_first_token_is_made_is_named_as_what_it_is(
    written: Any, monkeypatch: pytest.MonkeyPatch, appears: Any, reason: str
):
    looks = iter([None, appears])

    def get(_store: object, _name: str) -> str | None:
        seen = next(looks)
        if isinstance(seen, Exception):
            raise seen
        return seen

    monkeypatch.setattr(Store, "get", get)
    store = Store(None)
    with pytest.raises(TokenError) as raised:
        ensure_token(SecretResolver([store]), "env:API")
    assert raised.value.reason == reason
    assert (raised.value.__cause__, raised.value.__suppress_context__, "half" in str(raised.value)) == (
        None,
        reason == UNREADABLE,
        False,
    )
    assert (store.written, written.lines) == ([], [])


def test_an_agent_that_has_a_token_makes_none_when_the_store_has_lost_it(
    make_rig: Any, written: Any, monkeypatch: pytest.MonkeyPatch
):
    rig = make_rig()
    rig.store.token = None
    with monkeypatch.context() as patch:
        patch.setattr(Listening, "handle_request", lambda _server: 1 / 0)
        rig.until(lambda: written.text.count("api.listening_failed") >= 3)
    rig.until(lambda: rig.api.address is not None)
    assert answer(rig, OLD) == 200
    assert rig.store.written == []
    assert written.text.count("api.token_missing") == 1


# --- the gate alone -------------------------------------------------------------------


class Gate:
    """A ``TokenGate`` on a fake clock, whose store can be held up in the middle of a look."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.stored: str | None = OLD
        self.looks = 0
        self.reading, self.read_on = threading.Event(), threading.Event()
        self.read_on.set()
        self.gate = TokenGate(OLD, self.look, Throttle(self.clock), self.clock, REREAD_S)

    def look(self) -> str | None:
        self.looks += 1
        found = self.stored
        self.reading.set()
        assert self.read_on.wait(WAIT_S)
        return found

    def admits(self, token: str) -> int | None:
        headers = Message()
        headers["Authorization"] = f"Bearer {token}"
        return self.gate.admits(headers)


def test_the_first_look_and_every_other_comes_after_the_interval_and_only_with_traffic():
    rig = Gate()
    assert [rig.admits(OLD), rig.admits(WRONG), rig.gate.still_admits(1)] == [1, None, True]
    rig.clock.advance(REREAD_S - 0.01)
    assert rig.admits(OLD) == 1
    assert rig.looks == 0  # the gate was made with what had just been read
    rig.clock.advance(0.01)
    assert rig.looks == 0
    for _ in range(3):
        assert [rig.admits(OLD), rig.admits(WRONG), rig.gate.still_admits(1)] == [1, None, True]
    assert rig.looks == 1
    rig.clock.advance(REREAD_S)
    assert rig.gate.still_admits(1)
    assert rig.looks == 2


@pytest.mark.parametrize("wrong", [0.0, -1.0, math.inf, math.nan])
def test_the_interval_is_positive_and_finite(wrong: float):
    with pytest.raises(ValueError, match="positive and finite"):
        ApiLimits(token_reread_s=wrong)


@pytest.mark.parametrize("newest", [NEW, OLD])
def test_what_a_slow_look_found_does_not_undo_what_came_meanwhile(written: Any, newest: str):
    rig = Gate()
    rig.stored = WRONG  # usable, and outdated by the time the look ends
    rig.clock.advance(REREAD_S)
    rig.read_on.clear()
    with ThreadPoolExecutor(1) as pool:
        slow = pool.submit(rig.admits, OLD)
        assert rig.reading.wait(WAIT_S)
        rig.gate.accept(newest)
        rig.read_on.set()
        assert slow.result(WAIT_S) == (1 if newest == OLD else None)
    assert rig.admits(newest) == rig.gate.generation
    assert rig.admits(WRONG) is None
    assert fingerprint(WRONG) not in written.text


def test_changes_are_logged_in_their_order(written: Any):
    rig = Gate()
    tokens = [f"{number:040}" for number in range(16)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(rig.gate.accept, tokens))
    pairs = [re.findall(r"token_fingerprint': '(\w+)'", line) for line in written.lines]
    assert len(pairs) == 16
    assert [old for old, _ in pairs] == [fingerprint(OLD), *(new for _, new in pairs[:-1])]


# --- a new token while the agent runs -------------------------------------------------


def test_the_new_token_is_taken_when_it_is_shown_and_the_old_one_ends(make_rig: Any, written: Any):
    clock = FakeClock()
    rig = make_rig(ApiLimits(accept_s=0.02, heartbeat_s=1.0), clock=clock)
    with rig.stream() as stream:
        new = new_token(SecretResolver([rig.store]), "env:API")
        assert answer(rig, OLD) == 200  # until the next look
        clock.advance(REREAD_S)  # a heartbeat is due as well
        assert answer(rig, new) == 200
        assert b"id: " not in rest_within(stream, 2.0)  # it wakes once a second
        assert answer(rig, OLD) == 401
    rig.until(lambda: rig.listeners == 0)
    assert answer(rig, new) == 200
    changed = [line for line in written.lines if "api.token_changed" in line]
    assert len(changed) == 1
    assert fingerprint(OLD) in changed[0]
    assert fingerprint(new) in changed[0]


def rest_within(sock: socket.socket, seconds: float) -> bytes:
    """What comes until the server closes. All of it is under one deadline, so a heartbeat buys no time."""
    deadline = Deadline.after(seconds)
    data = b""
    while True:
        assert not deadline.expired, f"still open after {data!r}"
        sock.settimeout(deadline.remaining() + 0.001)
        block = sock.recv(65536)
        if not block:
            return data
        data += block


def test_the_old_token_ends_at_its_next_use_although_nobody_shows_the_new_one(make_rig: Any):
    clock = FakeClock()
    rig = make_rig(clock=clock)
    rig.store.token = NEW
    assert answer(rig, OLD) == 200
    clock.advance(REREAD_S)
    assert [answer(rig, OLD) for _ in range(2)] == [401, 401]
    assert answer(rig, NEW) == 200


def test_an_idle_stream_ends_by_itself_after_a_change(make_rig: Any):
    clock = FakeClock()
    rig = make_rig(ApiLimits(accept_s=0.02, look_s=0.02), clock=clock)
    with rig.stream() as stream:
        rig.store.token = NEW
        clock.advance(REREAD_S)
        assert rest_within(stream, WAIT_S) == b""
    assert rig.api._gate.generation == 2


def test_an_old_stream_gets_no_event_after_the_change_and_a_new_one_goes_on(make_rig: Any):
    clock = FakeClock()
    rig = make_rig(ApiLimits(accept_s=0.02, look_s=WAIT_S), clock=clock)  # so that only the event wakes it
    with rig.stream() as old:
        rig.store.token = rig.token = NEW
        clock.advance(REREAD_S)
        assert rig.ask("/v1/version").status == 200
        with rig.stream() as new:
            rig.rune(1)
            assert rig.rest(old) == b""
            assert rig.read_until(new, b"\n") == b"id: 1\n"
            rig.surface.close()


def test_a_stream_whose_token_changes_before_its_head_is_a_401(make_rig: Any, monkeypatch: pytest.MonkeyPatch):
    rig = make_rig()
    listen = rig.surface.listen

    def change_first(maxsize: int) -> Any:
        rig.api._gate.accept(NEW)
        return listen(maxsize)

    monkeypatch.setattr(rig.surface, "listen", change_first)
    assert answer(rig, OLD, "/v1/events") == 401
    rig.until(lambda: rig.listeners == 0)


def test_a_stream_whose_token_changes_behind_its_head_ends_before_it_waits(
    make_rig: Any, monkeypatch: pytest.MonkeyPatch
):
    rig = make_rig(ApiLimits(accept_s=0.02, look_s=WAIT_S))
    begin = Client.begin_stream

    def change_after(client: Client, media_type: str) -> None:
        begin(client, media_type)
        rig.api._gate.accept(NEW)

    monkeypatch.setattr(Client, "begin_stream", change_after)
    with rig.stream() as stream:
        assert rest_within(stream, WAIT_S / 2) == b""


def test_a_request_that_was_admitted_finishes(make_rig: Any):
    asked, go_on = threading.Event(), threading.Event()

    def metrics() -> list[Any]:
        asked.set()
        assert go_on.wait(WAIT_S)
        return []

    clock = FakeClock()
    rig = make_rig(clock=clock, metrics=metrics)
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(answer, rig, OLD, "/v1/metrics")
        assert asked.wait(WAIT_S)
        rig.store.token = NEW
        clock.advance(REREAD_S)
        assert answer(rig, NEW) == 200
        go_on.set()
        assert waiting.result(WAIT_S) == 200


def test_wrong_tokens_cost_one_look_in_an_interval_whoever_sends_them(make_rig: Any):
    clock = FakeClock()
    rig = make_rig(clock=clock)
    asked = rig.store.asked

    def flood() -> None:
        with ThreadPoolExecutor(6) as pool:
            tokens = [WRONG, WRONG, OLD] * 10
            assert list(pool.map(lambda token: answer(rig, token), tokens)) == [401, 401, 200] * 10

    for looks in (1, 2):
        clock.advance(REREAD_S)
        flood()
        clock.advance(REREAD_S - 0.1)
        flood()
        assert rig.store.asked == asked + looks


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer short", f"Basic {WRONG}", f"Bearer {WRONG}="])
def test_what_can_be_no_token_costs_no_look(make_rig: Any, header: str):
    clock = FakeClock()
    rig = make_rig(clock=clock)
    clock.advance(REREAD_S)
    asked = rig.store.asked
    assert rig.ask("/v1/version", headers={"Authorization": header}).status == 401
    assert rig.store.asked == asked


@pytest.mark.parametrize("reader", [OLD, NEW])
def test_a_slow_store_holds_up_only_the_request_that_reads_it(
    make_rig: Any, monkeypatch: pytest.MonkeyPatch, reader: str
):
    reading, read_on = threading.Event(), threading.Event()
    clock = FakeClock()
    rig = make_rig(clock=clock)

    def hang(_store: object, _name: str) -> str:
        reading.set()
        assert read_on.wait(WAIT_S)
        return NEW

    monkeypatch.setattr(Store, "get", hang)
    clock.advance(REREAD_S)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(answer, rig, reader)
        try:
            assert reading.wait(WAIT_S)
            assert [answer(rig, OLD), answer(rig, NEW), answer(rig, OLD)] == [200, 401, 200]
            assert not first.done()
        finally:
            read_on.set()
        assert first.result(WAIT_S) == (200 if reader == NEW else 401)


def test_wrong_tokens_without_a_pause_neither_keep_the_new_one_out_nor_the_old_one_in(make_rig: Any):
    clock = FakeClock()
    rig = make_rig(clock=clock)
    rig.store.token = NEW
    clock.advance(REREAD_S)
    assert answer(rig, WRONG) == 401  # it had the turn, and the store held the new token then
    assert rig.api._gate.generation == 1  # which nobody with a right to it has asked about yet
    assert answer(rig, NEW) == 200
    rig.store.token = OLD
    clock.advance(REREAD_S)
    assert answer(rig, WRONG) == 401
    assert answer(rig, NEW) == 401  # the current one, and it learns that it is current no more
    assert answer(rig, OLD) == 200


def test_a_token_seen_in_the_store_and_replaced_since_is_not_taken(make_rig: Any):
    clock = FakeClock()
    rig = make_rig(clock=clock)
    rig.store.token = NEW
    clock.advance(REREAD_S)
    assert answer(rig, WRONG) == 401
    rig.store.token = OLD
    asked = rig.store.asked
    assert [answer(rig, NEW) for _ in range(3)] == [401] * 3
    assert rig.store.asked == asked + 1
    assert answer(rig, OLD) == 200


@pytest.mark.parametrize("stored", [None, "x" * (MIN_TOKEN_LENGTH - 1), NEW + "=", NEW + "\n"])
def test_a_store_without_a_usable_token_changes_nothing(make_rig: Any, written: Any, stored: str | None):
    clock = FakeClock()
    rig = make_rig(clock=clock)
    rig.store.token = stored
    asked = rig.store.asked
    for looks, (sent, status) in enumerate([(NEW, 401), (OLD, 200), (NEW, 401)], start=1):
        clock.advance(REREAD_S)
        assert answer(rig, sent) == status
        assert rig.store.asked == asked + looks
    if stored is not None:
        assert rig.ask("/v1/version", headers={"Authorization": f"Bearer {stored.strip()}"}).status == 401
        assert stored.strip() not in written.text
    assert rig.store.written == []
    assert written.text.count("api.token_not_reread") == 1
    assert "api.token_changed" not in written.text


def test_a_store_that_fails_locks_nobody_out(make_rig: Any, written: Any):
    clock = FakeClock()
    rig = make_rig(ApiLimits(accept_s=0.02, look_s=0.02), clock=clock)
    rig.store.token = NEW
    rig.store.error = OSError(5, "half-of-the-secret")
    with rig.stream() as stream:
        for _ in range(3):
            clock.advance(REREAD_S)
            assert answer(rig, NEW) == 401
            assert answer(rig, OLD) == 200
        rig.rune(1)
        assert rig.read_until(stream, b"\n") == b"id: 1\n"
        failed = [line for line in written.lines if "api.token_not_reread" in line]
        assert len(failed) == 1
        assert "{'reason': 'token_unreadable', 'detail': 'OSError 5', 'failed_count': 1}" in failed[0]
        assert "half-of-the-secret" not in written.text
        rig.store.error = None
        clock.advance(REREAD_S)
        assert answer(rig, NEW) == 200


def test_a_token_found_when_listening_begins_again_ends_the_old_streams_too(
    make_rig: Any, monkeypatch: pytest.MonkeyPatch
):
    rig = make_rig(ApiLimits(accept_s=0.02, retry_s=0.05, look_s=0.05), clock=FakeClock())  # no look is ever due
    with rig.stream() as stream:
        rig.store.token = NEW
        with monkeypatch.context() as patch:
            patch.setattr(Listening, "handle_request", lambda _server: 1 / 0)
            rig.until(lambda: rig.api._gate.generation == 2)
        assert rig.rest(stream) == b""


# --- where the token is not -----------------------------------------------------------


@pytest.fixture
def ring(monkeypatch: pytest.MonkeyPatch) -> Iterator[RingBufferHandler]:
    """The ring buffer behind ``/v1/logs``, with what the token's modules really log in it."""
    handler = RingBufferHandler()
    logger = logging.getLogger("maple.test.token")
    logger.setLevel("INFO")
    logger.propagate = False
    logger.addHandler(handler)
    real = structlog.wrap_logger(
        logger,
        processors=[structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        wrapper_class=structlog.stdlib.BoundLogger,
    )
    for module in (auth, tokens):
        monkeypatch.setattr(module, "log", real)
    yield handler
    logger.removeHandler(handler)


def test_neither_token_is_in_the_log_and_the_page_of_it_has_no_fingerprint(make_rig: Any, ring: RingBufferHandler):
    clock = FakeClock()
    store = Store(None)
    rig = make_rig(store=store, clock=clock, logs=ring)
    assert rig.api.wait_listening(WAIT_S)
    [old] = store.written
    rig.token = old
    before = rig.ask("/v1/logs")
    rig.token = new = new_token(SecretResolver([store]), "env:API")
    clock.advance(REREAD_S)
    after = rig.ask("/v1/logs")
    refused = rig.ask("/v1/version", headers={"Authorization": f"Bearer {old}"})
    assert [answer.status for answer in (before, after, refused)] == [200, 200, 401]

    def shown(page: Any) -> list[tuple[str, dict[str, Any]]]:
        return [(line["event"], line["fields"]) for line in page.json["lines"]]

    assert shown(before) == [("api.token_created", {})]
    assert shown(after) == [("api.token_created", {}), ("api.token_changed", {})]
    logged = str(ring.tail(10))
    said = b"".join(answer.body + str(answer.headers).encode() for answer in (before, after, refused)).decode()
    for token in (old, new):
        assert fingerprint(token) in logged  # so these are the real records
        assert fingerprint(token) not in said
        assert token not in logged + said + repr(rig.api._gate._accepted)
