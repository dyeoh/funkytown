"""Settings layering, secret references/stores and the log ring buffer."""

import logging
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from maple_core import secrets
from maple_core.errors import SecretUnavailableError, SettingsError
from maple_core.logging import RingBufferHandler
from maple_core.secrets import DpapiFileStore, EnvStore, SecretResolver, is_secret_ref, parse_ref
from maple_core.settings import apply_patch, env_overrides, load_settings, read_toml, write_toml
from pydantic import BaseModel


class Api(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8377
    token: str = "dpapi:agent_api_token"


class Demo(BaseModel):
    name: str = "agent"
    debug: bool = False
    api: Api = Api()


def test_layers_defaults_toml_env_cli(tmp_path: Path):
    toml = tmp_path / "agent.toml"
    toml.write_text('name = "vm1"\n[api]\nport = 9000\n', encoding="utf-8")
    env = {"MAPLE_API__PORT": "9100", "MAPLE_DEBUG": "true", "OTHER": "x"}
    settings = load_settings(Demo, toml, environ=env, cli={"api.host": "0.0.0.0"})
    assert settings.name == "vm1"  # toml
    assert settings.api.port == 9100  # env beats toml
    assert settings.debug is True  # env JSON-parsed
    assert settings.api.host == "0.0.0.0"  # cli beats all


def test_env_overrides_nesting_and_strings():
    assert env_overrides("MAPLE_", {"MAPLE_A__B__C": "x y", "MAPLE_N": "3"}) == {"a": {"b": {"c": "x y"}}, "n": 3}


def test_invalid_values_raise_settings_error(tmp_path: Path):
    with pytest.raises(SettingsError):
        load_settings(Demo, None, environ={"MAPLE_API__PORT": '"not-a-port"'})
    bad = tmp_path / "bad.toml"
    bad.write_text("name = ", encoding="utf-8")
    with pytest.raises(SettingsError):
        read_toml(bad)


def test_a_settings_error_names_the_setting_and_not_its_value():
    pasted = "".join(["s3", "cret"])  # in two parts: a traceback shows this source too
    with pytest.raises(SettingsError, match=r"api\.port") as loading:
        load_settings(Demo, None, environ={}, cli={"api.port": pasted})
    with pytest.raises(SettingsError, match=r"api\.port") as patching:
        apply_patch(Demo(), {"api.port": pasted})
    for raised in (loading, patching):
        assert "s3cret" not in "".join(traceback.format_exception(raised.value))


def test_apply_patch_revalidates_and_write_round_trips(tmp_path: Path):
    patched = apply_patch(Demo(), {"api.port": 1234, "debug": True})
    assert patched.api.port == 1234
    assert patched.debug
    with pytest.raises(SettingsError):
        apply_patch(Demo(), {"api.port": "nope"})
    path = tmp_path / "out" / "agent.toml"
    write_toml(patched, path)
    assert load_settings(Demo, path, environ={}) == patched


def test_secret_refs_parse_and_resolve_from_env():
    assert parse_ref("credman:maple/twilio") == ("credman", "maple/twilio")
    assert is_secret_ref("dpapi:x")
    assert not is_secret_ref("plain")
    assert not is_secret_ref(3)
    with pytest.raises(ValueError, match="invalid secret reference"):
        parse_ref("vault:x")
    resolver = SecretResolver([EnvStore({"TOKEN": "s3cret"})])
    assert resolver.resolve("env:TOKEN") == "s3cret"
    with pytest.raises(SecretUnavailableError, match="not set"):
        resolver.resolve("env:MISSING")
    with pytest.raises(SecretUnavailableError, match="no store"):
        resolver.resolve("credman:x")


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_dpapi_store_round_trip_and_ciphertext_on_disk(tmp_path: Path):
    store = DpapiFileStore(tmp_path)
    store.set("twilio/token", "hunter2")
    files = list(tmp_path.iterdir())
    assert len(files) == 1
    assert b"hunter2" not in files[0].read_bytes()
    assert store.get("twilio/token") == "hunter2"
    assert store.get("missing") is None


class Memory:
    """A store that can be written. ``broken`` is there, and cannot be read."""

    scheme = "env"

    def __init__(self, **values: str) -> None:
        self.values = values

    def get(self, name: str) -> str | None:
        if name == "broken":
            raise PermissionError(13, "denied")
        return self.values.get(name)

    def set(self, name: str, value: str) -> None:
        self.values[name] = value


def test_not_there_and_there_but_unreadable_are_told_apart():
    resolver = SecretResolver([Memory(empty="", there="x")])
    assert [resolver.find(f"env:{name}") for name in ("missing", "empty", "there")] == [None, "", "x"]
    for call in (resolver.find, resolver.resolve):
        with pytest.raises(PermissionError):
            call("env:broken")
        with pytest.raises(SecretUnavailableError, match="no store"):  # not None: nobody looked
            call("credman:x")


def test_a_new_secret_replaces_nothing():
    store = Memory(there="old")
    resolver = SecretResolver([store])
    assert not resolver.store_new("env:there", "new")
    with pytest.raises(PermissionError):
        resolver.store_new("env:broken", "new")
    assert store.values == {"there": "old"}
    assert resolver.store_new("env:missing", "new")
    resolver.store("env:there", "newer")
    assert store.values == {"there": "newer", "missing": "new"}


def test_a_write_that_never_ends_makes_the_next_give_up(monkeypatch: pytest.MonkeyPatch):
    begun, go_on = threading.Event(), threading.Event()

    class Slow(Memory):
        def set(self, name: str, value: str) -> None:
            begun.set()
            assert go_on.wait(20)
            super().set(name, value)

    monkeypatch.setattr(secrets, "WRITE_WAIT_S", 0.05)
    store = Slow()
    resolver = SecretResolver([store])
    refused = [(resolver, "another thread")]
    if sys.platform == "win32":
        refused.append((SecretResolver([store]), "another program"))
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(resolver.store, "env:a", "1")
        assert begun.wait(20)
        for other, why in refused:
            with pytest.raises(SecretUnavailableError, match=why):
                other.store_new("env:a", "2")
        go_on.set()
        first.result(20)
    assert store.values == {"a": "1"}
    assert not resolver.store_new("env:a", "2")  # the lock is free again


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_a_damaged_dpapi_file_raises_and_is_left_as_it_is(tmp_path: Path):
    resolver = SecretResolver([DpapiFileStore(tmp_path)])
    assert resolver.find("dpapi:token") is None
    resolver.store("dpapi:token", "hunter2")
    path = tmp_path / "token.bin"
    not_text = secrets._dpapi(b"\xffhunter2", protect=True)
    for damaged in (b"", path.read_bytes()[:-20], b"rubbish", not_text):
        path.write_bytes(damaged)
        for call in (resolver.find, resolver.resolve, lambda ref: resolver.store_new(ref, "new")):
            with pytest.raises(SecretUnavailableError):
                call("dpapi:token")
        assert path.read_bytes() == damaged


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_of_resolvers_that_start_together_one_writes(tmp_path: Path):
    together = threading.Barrier(8)

    def start(number: int) -> bool:
        resolver = SecretResolver([DpapiFileStore(tmp_path / "secrets")])
        together.wait(20)
        return resolver.store_new("dpapi:token", str(number))

    with ThreadPoolExecutor(8) as pool:
        wrote = list(pool.map(start, range(8)))
    assert wrote.count(True) == 1
    assert DpapiFileStore(tmp_path / "secrets").get("token") == str(wrote.index(True))


def test_ring_buffer_keeps_newest_with_extra_fields():
    ring = RingBufferHandler(capacity=3)
    logger = logging.getLogger("test.ring")
    logger.addHandler(ring)
    logger.setLevel(logging.INFO)
    try:
        for i in range(5):
            logger.info("tick %d", i, extra={"step": i})
    finally:
        logger.removeHandler(ring)
    tail = ring.tail(10)
    assert [r["event"] for r in tail] == ["tick 2", "tick 3", "tick 4"]
    assert tail[-1]["fields"] == {"step": 4}
    assert tail[-1]["level"] == "info"
    assert ring.tail(0) == []
