"""The API token's life: made once, never replaced in silence, taken anew by a running agent, and named nowhere."""

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from conftest import Store
from maple_agent.api import ApiLimits
from maple_agent.api.server import Listening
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
from maple_core.secrets import DpapiFileStore, EnvStore, SecretResolver
from maple_core.timing import FakeClock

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


def test_agents_that_start_together_use_one_token():
    store = Store(None)
    secrets = SecretResolver([store])
    together = threading.Barrier(8)

    def start(_number: int) -> str:
        together.wait(WAIT_S)
        return ensure_token(secrets, "env:API")

    with ThreadPoolExecutor(8) as pool:
        tokens = set(pool.map(start, range(8)))
    assert [*tokens] == store.written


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


# --- a new token while the agent runs -------------------------------------------------


def test_a_new_token_is_taken_at_its_first_request_and_the_old_one_ends(make_rig: Any, written: Any):
    rig = make_rig()
    with rig.stream() as stream:
        new = new_token(SecretResolver([rig.store]), "env:API")
        assert answer(rig, OLD) == 200  # nobody has shown the new one yet
        assert answer(rig, new) == 200
        assert answer(rig, OLD) == 401
        stream.settimeout(5.0)  # it looks once a second
        assert rig.rest(stream) == b""
    rig.until(lambda: rig.listeners == 0)
    assert answer(rig, new) == 200
    changed = [line for line in written.lines if "api.token_changed" in line]
    assert len(changed) == 1
    assert fingerprint(OLD) in changed[0]
    assert fingerprint(new) in changed[0]


def test_an_old_stream_gets_no_event_after_the_change_and_a_new_one_goes_on(make_rig: Any):
    rig = make_rig(ApiLimits(accept_s=0.02, look_s=WAIT_S))  # so that only the event wakes it
    with rig.stream() as old:
        rig.store.token = rig.token = NEW
        assert rig.ask("/v1/version").status == 200
        with rig.stream() as new:
            rig.rune(1)
            assert rig.rest(old) == b""
            assert rig.read_until(new, b"\n") == b"id: 1\n"
            new.close()
            rig.rune(2)  # wakes it, to notice that its client has gone
            rig.surface.close()


def test_a_request_that_was_admitted_finishes(make_rig: Any):
    asked, go_on = threading.Event(), threading.Event()

    def metrics() -> list[Any]:
        asked.set()
        assert go_on.wait(WAIT_S)
        return []

    rig = make_rig(metrics=metrics)
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(answer, rig, OLD, "/v1/metrics")
        assert asked.wait(WAIT_S)
        rig.store.token = NEW
        assert answer(rig, NEW) == 200
        go_on.set()
        assert waiting.result(WAIT_S) == 200


def test_wrong_tokens_cost_one_look_in_an_interval_whoever_sends_them(make_rig: Any):
    clock = FakeClock()
    rig = make_rig(clock=clock)
    asked = rig.store.asked

    def flood() -> None:
        with ThreadPoolExecutor(6) as pool:
            assert set(pool.map(lambda _number: answer(rig, WRONG), range(30))) == {401}

    flood()
    assert rig.store.asked == asked + 1
    clock.advance(REREAD_S - 0.1)
    flood()
    assert rig.store.asked == asked + 1
    clock.advance(0.2)
    flood()
    assert rig.store.asked == asked + 2


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer short", f"Basic {WRONG}", f"Bearer {WRONG}="])
def test_what_can_be_no_token_costs_no_look(rig: Any, header: str):
    asked = rig.store.asked
    assert rig.ask("/v1/version", headers={"Authorization": header}).status == 401
    assert rig.store.asked == asked


def test_while_the_store_is_read_nobody_waits_for_it(make_rig: Any, monkeypatch: pytest.MonkeyPatch):
    reading, read_on = threading.Event(), threading.Event()
    rig = make_rig()

    def hang(_store: object, _name: str) -> str:
        reading.set()
        assert read_on.wait(WAIT_S)
        return NEW

    monkeypatch.setattr(Store, "get", hang)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(answer, rig, NEW)
        try:
            assert reading.wait(WAIT_S)
            assert answer(rig, OLD) == 200
            assert answer(rig, NEW) == 401  # one thread reads, and the others are refused at once
            assert not first.done()
        finally:
            read_on.set()
        assert first.result(WAIT_S) == 200


def test_wrong_tokens_without_a_pause_cannot_keep_the_new_one_out(make_rig: Any):
    clock = FakeClock()
    rig = make_rig(clock=clock)
    rig.store.token = NEW
    assert answer(rig, WRONG) == 401  # it had the turn, and the store held the new token then
    assert answer(rig, NEW) == 200
    rig.store.token = OLD
    assert answer(rig, OLD) == 401  # the turn is used, and nobody has seen this one in the store
    clock.advance(REREAD_S)
    assert answer(rig, OLD) == 200


def test_a_token_seen_in_the_store_and_replaced_since_is_not_taken(make_rig: Any):
    rig = make_rig(clock=FakeClock())
    rig.store.token = NEW
    assert answer(rig, WRONG) == 401
    rig.store.token = OLD
    asked = rig.store.asked
    assert [answer(rig, NEW) for _ in range(3)] == [401] * 3
    assert rig.store.asked == asked + 1
    assert answer(rig, OLD) == 200


@pytest.mark.parametrize("stored", [None, "too-short", NEW + "=", NEW + "\n"])
def test_a_store_without_a_usable_token_changes_nothing(make_rig: Any, written: Any, stored: str | None):
    clock = FakeClock()
    rig = make_rig(clock=clock)
    rig.store.token = stored
    for sent in (stored or NEW, NEW):
        assert answer(rig, sent.strip()) == 401
        clock.advance(REREAD_S)
    assert answer(rig, OLD) == 200
    assert rig.store.written == []
    assert written.text.count("api.token_not_reread") == 1
    assert "api.token_changed" not in written.text


def test_a_store_that_fails_keeps_the_token_it_has(make_rig: Any, written: Any):
    clock = FakeClock()
    rig = make_rig(clock=clock)
    rig.store.token = NEW
    rig.store.error = OSError(5, "half-of-the-secret")
    for _ in range(3):
        assert answer(rig, NEW) == 401
        assert answer(rig, OLD) == 200
        clock.advance(REREAD_S)
    failed = [line for line in written.lines if "api.token_not_reread" in line]
    assert len(failed) == 1
    assert "{'reason': 'token_unreadable', 'detail': 'OSError 5', 'failed_count': 1}" in failed[0]
    rig.store.error = None
    assert answer(rig, NEW) == 200


def test_a_token_found_when_listening_begins_again_ends_the_old_streams_too(
    make_rig: Any, monkeypatch: pytest.MonkeyPatch
):
    rig = make_rig(ApiLimits(accept_s=0.02, retry_s=0.05, look_s=0.05))
    with rig.stream() as stream:
        rig.store.token = NEW
        with monkeypatch.context() as patch:
            patch.setattr(Listening, "handle_request", lambda _server: 1 / 0)
            rig.until(lambda: rig.api._gate.generation == 2)
        assert rig.rest(stream) == b""


# --- where the token is not -----------------------------------------------------------


def test_neither_token_is_in_a_log_line_or_an_answer_and_no_answer_has_a_fingerprint(make_rig: Any, written: Any):
    fields = {"old_token_fingerprint": fingerprint(OLD), "new_token_fingerprint": fingerprint(NEW), "port": 1}
    made = {"token_fingerprint": fingerprint(OLD)}
    rig = make_rig()
    for number, given in enumerate((fields, made)):
        line = {"ts": 1766500000.0 + number, "level": "info", "event": "api.x", "logger": "l", "fields": given}
        rig.logs.records.append(line)
    before = [rig.ask(path) for path in ("/v1/version", "/v1/logs", "/v1/metrics", "/v1/status")]
    rig.store.token = rig.token = NEW
    answers = [*before, rig.ask("/v1/logs"), rig.ask("/v1/version", headers={"Authorization": f"Bearer {OLD}"})]
    assert [line["fields"] for line in answers[1].json["lines"]] == [{"port": 1}, {}]
    said = b"".join(answer.body + str(answer.headers).encode() for answer in answers).decode()
    for token in (OLD, NEW):
        assert token not in written.text
        assert token not in said
        assert fingerprint(token) not in said
        assert token not in repr(rig.api._gate._accepted)
