"""Secrets that are missing, damaged or written by two at once: ``find``, ``store_new`` and the lock between processes.

The file store runs everywhere here: where the cipher is not what is tested, a plain one stands in for DPAPI.
"""

import subprocess
import sys
import threading
import types
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from maple_core import secrets
from maple_core.errors import SecretNotStoredError, SecretUnavailableError, WaitTimeoutError, error_kind
from maple_core.file_lock import file_lock
from maple_core.secrets import CredManStore, DpapiFileStore, EnvStore, SecretResolver, SecretStore
from maple_core.timing import Deadline

WAIT_S = 20.0
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")

CHILD = """
import sys
from pathlib import Path
from maple_core import secrets
from maple_core.file_lock import file_lock
from maple_core.timing import Deadline

secrets._dpapi = lambda data, *, protect: data
job, folder, value = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
store = secrets.DpapiFileStore(folder)
if job == "hold":
    with file_lock(store.lock_file("token"), Deadline.after(20)):
        print("ready", flush=True)
        sys.stdin.readline()
else:
    print("ready", flush=True)
    sys.stdin.readline()
    print(*secrets.SecretResolver([store]).store_new("dpapi:token", value), flush=True)
"""


class Memory:
    """A store that can be written. ``broken`` is there, and cannot be read."""

    scheme = "env"

    def __init__(self, **values: str) -> None:
        self.values = values

    def lock_file(self, name: str) -> Path | None:
        return None

    def get(self, name: str) -> str | None:
        if name == "broken":
            raise PermissionError(13, "denied")
        return self.values.get(name)

    def set(self, name: str, value: str) -> None:
        self.values[name] = value


@pytest.fixture
def plain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(secrets, "_dpapi", lambda data, *, protect: data)


# --- what is there --------------------------------------------------------------------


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
    assert resolver.store_new("env:there", "new") == ("old", False)
    with pytest.raises(PermissionError):
        resolver.store_new("env:broken", "new")
    assert store.values == {"there": "old"}
    assert resolver.store_new("env:missing", "new") == ("new", True)
    resolver.store("env:there", "newer")
    assert store.values == {"there": "newer", "missing": "new"}


@windows_only
def test_a_damaged_dpapi_file_raises_and_is_left_as_it_is(tmp_path: Path):
    resolver = SecretResolver([DpapiFileStore(tmp_path)])
    assert resolver.find("dpapi:token") is None
    resolver.store("dpapi:token", "hunter2")
    path = tmp_path / "token.bin"
    not_text = secrets._dpapi(b"\xffhunter2", protect=True)
    calls: tuple[Callable[[str], object], ...] = (
        resolver.find,
        resolver.resolve,
        lambda ref: resolver.store_new(ref, "new"),
    )
    for damaged in (b"", path.read_bytes()[:-20], b"rubbish", not_text):
        path.write_bytes(damaged)
        for call in calls:
            with pytest.raises(SecretUnavailableError):
                call("dpapi:token")
        assert path.read_bytes() == damaged


def test_what_is_said_of_an_error_is_its_type_and_number():
    class Pywin32Error(Exception):
        winerror = 1312

    said = [error_kind(exc) for exc in (OSError(5, "private"), Pywin32Error("private"), ValueError("private"))]
    assert said == ["OSError 5", "Pywin32Error 1312", "ValueError"]


# --- the other stores -----------------------------------------------------------------


class Keyring(types.ModuleType):
    """Stands in for ``keyring``: None for what is absent, its own error for what it cannot reach."""

    def __init__(self) -> None:
        super().__init__("keyring")
        self.held: dict[tuple[str, str], str] = {}
        self.error: Exception | None = None
        self.forgets = False

    def get_password(self, service: str, user: str) -> str | None:
        if self.error is not None:
            raise self.error
        return self.held.get((service, user))

    def set_password(self, service: str, user: str, value: str) -> None:
        if not self.forgets:
            self.held[service, user] = value


@pytest.fixture
def keyring(monkeypatch: pytest.MonkeyPatch) -> Keyring:
    module = Keyring()
    monkeypatch.setitem(sys.modules, "keyring", module)
    return module


def test_the_credential_manager_keeps_to_the_contract(keyring: Keyring, tmp_path: Path):
    resolver = SecretResolver([CredManStore(tmp_path / "locks")])
    assert resolver.find("credman:maple/api") is None
    keyring.error = RuntimeError("no logon session")
    with pytest.raises(RuntimeError):
        resolver.find("credman:maple/api")
    with pytest.raises(RuntimeError):
        resolver.store_new("credman:maple/api", "new")
    assert keyring.held == {}
    keyring.error = None
    assert resolver.store_new("credman:maple/api", "new") == ("new", True)
    assert resolver.store_new("credman:maple/api", "newer") == ("new", False)
    assert [path.name for path in (tmp_path / "locks").iterdir()] == ["credman-maple_api.lock"]
    assert SecretResolver([CredManStore()]).store_new("credman:x", "1") == ("1", True)  # without a folder


def test_a_store_that_forgets_what_it_was_given_is_noticed(keyring: Keyring):
    keyring.forgets = True  # as keyring's null backend does
    with pytest.raises(SecretNotStoredError, match="did not keep"):
        SecretResolver([CredManStore()]).store_new("credman:x", "new")


def test_the_environment_cannot_be_written_and_says_so():
    resolver = SecretResolver([EnvStore({"THERE": "x", "EMPTY": ""})])
    assert [resolver.find(f"env:{name}") for name in ("THERE", "EMPTY", "MISSING")] == ["x", "", None]
    assert resolver.store_new("env:THERE", "new") == ("x", False)
    for write in (resolver.store, resolver.store_new):
        with pytest.raises(SecretNotStoredError, match="read-only"):
            write("env:MISSING", "new")


def test_a_store_that_refuses_is_named_without_its_text(monkeypatch: pytest.MonkeyPatch):
    def refuse(_store: object, _name: str, _value: str) -> None:
        raise OSError(28, "private")

    monkeypatch.setattr(Memory, "set", refuse)
    with pytest.raises(SecretNotStoredError) as raised:
        SecretResolver([Memory()]).store_new("env:x", "new")
    assert raised.value.kind == "OSError 28"
    assert "private" not in str(raised.value)
    assert raised.value.__cause__ is None


# --- the file -------------------------------------------------------------------------


def test_a_write_that_fails_leaves_the_old_file_and_no_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def fail(*_args: object, **_options: object) -> bytes:
        raise SecretUnavailableError("no DPAPI")

    store = DpapiFileStore(tmp_path / "secrets")
    with monkeypatch.context() as patch:
        patch.setattr(secrets, "_dpapi", fail)
        with pytest.raises(SecretUnavailableError):
            store.set("token", "new")
    assert not (tmp_path / "secrets").exists()  # encrypted before anything is made
    monkeypatch.setattr(secrets, "_dpapi", lambda data, *, protect: data)
    store.set("token", "old")
    monkeypatch.setattr(secrets, "REPLACE_WAIT_S", 0.03)
    for broken in ("fsync", "replace"):
        with monkeypatch.context() as patch:
            owner = secrets.os if broken == "fsync" else Path
            patch.setattr(owner, broken, lambda *_args: (_ for _ in ()).throw(PermissionError(13, "in use")))
            with pytest.raises(PermissionError):
                store.set("token", "new")
        assert [path.name for path in (tmp_path / "secrets").iterdir()] == ["token.bin"]
        assert store.get("token") == "old"


@pytest.mark.usefixtures("plain")
def test_a_file_that_is_being_read_is_replaced_when_its_reader_has_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    store = DpapiFileStore(tmp_path)
    store.set("token", "old")
    waits: list[float] = []
    if sys.platform == "win32":
        reader = (tmp_path / "token.bin").open("rb")

        def wait(seconds: float) -> None:
            waits.append(seconds)
            reader.close()

        monkeypatch.setattr(secrets, "sleep", wait)
    store.set("token", "new")
    assert store.get("token") == "new"
    assert len(waits) == (1 if sys.platform == "win32" else 0)


# --- two writers ----------------------------------------------------------------------


def test_two_threads_and_two_resolvers_wait_under_one_deadline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    begun, go_on = threading.Event(), threading.Event()

    class Slow(Memory):
        def lock_file(self, name: str) -> Path | None:
            return tmp_path / f"{name}.lock"

        def set(self, name: str, value: str) -> None:
            begun.set()
            assert go_on.wait(WAIT_S)
            super().set(name, value)

    monkeypatch.setattr(secrets, "WRITE_WAIT_S", 0.05)
    store = Slow()
    resolver = SecretResolver([store])
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(resolver.store, "env:a", "1")
        assert begun.wait(WAIT_S)
        for other, why in ((resolver, "another thread"), (SecretResolver([store]), "another program")):
            with pytest.raises(SecretNotStoredError, match=f"timed out: {why}"):
                other.store_new("env:a", "2")
        go_on.set()
        first.result(WAIT_S)
    assert resolver.store_new("env:a", "2") == ("1", False)  # the lock is free again


def test_a_lock_that_cannot_be_had_is_not_a_timeout(tmp_path: Path):
    (tmp_path / "secrets").write_bytes(b"a file where the folder belongs")
    store: SecretStore = DpapiFileStore(tmp_path / "secrets")
    with pytest.raises(SecretNotStoredError, match=r"the lock failed: \w+Error \d+$"):
        SecretResolver([store]).store("dpapi:token", "x")


def test_a_lock_keeps_errors_of_its_block_as_they_are(tmp_path: Path):
    class Broken(Memory):
        def lock_file(self, name: str) -> Path | None:
            return tmp_path / name

    with pytest.raises(PermissionError):
        SecretResolver([Broken()]).store_new("env:broken", "x")


def child(job: str, folder: Path, value: str = "") -> subprocess.Popen[str]:
    """A process that has started and waits for a line on its standard input."""
    process = subprocess.Popen(
        [sys.executable, "-c", CHILD, job, str(folder), value], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    assert process.stdout is not None
    assert process.stdout.readline() == "ready\n"
    return process


@pytest.mark.usefixtures("plain")
def test_of_processes_that_start_together_one_writes(tmp_path: Path):
    children = [child("write", tmp_path / "secrets", str(number)) for number in range(3)]
    for process in children:
        assert process.stdin is not None
        process.stdin.write("go\n")
        process.stdin.flush()
    said = [process.communicate(timeout=WAIT_S)[0].split() for process in children]
    held = DpapiFileStore(tmp_path / "secrets").get("token")
    assert {value for value, _ in said} == {held}
    assert [value for value, wrote in said if wrote == "True"] == [held]


@pytest.mark.usefixtures("plain")
def test_the_lock_of_a_process_that_dies_is_free_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    resolver = SecretResolver([DpapiFileStore(tmp_path)])
    holder = child("hold", tmp_path)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(secrets, "WRITE_WAIT_S", 0.05)
            with pytest.raises(SecretNotStoredError, match="timed out: another program"):
                resolver.store_new("dpapi:token", "x")
        with pytest.raises(WaitTimeoutError), file_lock(tmp_path / "token.lock", Deadline.after(0)):
            pass
    finally:
        holder.kill()
        holder.communicate(timeout=WAIT_S)
    assert resolver.store_new("dpapi:token", "x") == ("x", True)
