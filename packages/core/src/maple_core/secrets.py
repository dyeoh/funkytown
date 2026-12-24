"""Secret references and stores (ADR-0006).

Settings never contain secrets, only references::

    "dpapi:twilio_auth_token"      DPAPI-encrypted file (primary on headless VMs)
    "credman:maple/twilio"         Windows Credential Manager (default on bare metal)
    "env:MAPLE_TWILIO_TOKEN"       environment variable (CI and tests)

Why both: Credential Manager is tied to an interactive logon session and can
fail when the agent runs as a scheduled task on a headless VM, while DPAPI
(user scope) works for that service account without a session.

A secret that is not there and one that is there but cannot be read are two different
things: ``find`` returns None for the first only, and ``store_new`` replaces neither.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from collections.abc import Generator
from contextlib import ExitStack, contextmanager, suppress
from ctypes import wintypes
from pathlib import Path
from secrets import token_hex
from typing import Protocol

from .errors import SecretNotStoredError, SecretUnavailableError, WaitTimeoutError, error_kind
from .file_lock import file_lock
from .timing import DEFAULT_POLL_S, Deadline, sleep

SCHEMES = ("dpapi", "credman", "env")
KEYRING_USERNAME = "maple"
CRYPTPROTECT_UI_FORBIDDEN = 0x1  # fail rather than open a prompt that nobody is there to answer
WRITE_WAIT_S = 5.0  # for another thread and another program, together, to finish writing a secret
REPLACE_WAIT_S = 1.0  # for a reader to close the file that is to be replaced


def parse_ref(ref: str) -> tuple[str, str]:
    """Split ``"scheme:name"``; raise ``ValueError`` on unknown schemes."""
    scheme, sep, name = ref.partition(":")
    if not sep or scheme not in SCHEMES or not name:
        raise ValueError(f"invalid secret reference {ref!r} (expected one of {SCHEMES} + ':name')")
    return scheme, name


def is_secret_ref(value: object) -> bool:
    """True if ``value`` looks like a secret reference string."""
    if not isinstance(value, str):
        return False
    try:
        parse_ref(value)
    except ValueError:
        return False
    return True


class SecretStore(Protocol):
    """Read/write one kind of secret storage."""

    scheme: str

    def lock_file(self, name: str) -> Path | None:
        """The file whose lock keeps other programs from writing this secret; None when no other can."""
        ...

    def get(self, name: str) -> str | None:
        """The secret, or None if it is not set. One that is there but cannot be read raises."""
        ...

    def set(self, name: str, value: str) -> None:
        """Store or replace the secret."""
        ...


class EnvStore:
    """Secrets from environment variables (read-only)."""

    scheme = "env"

    def __init__(self, environ: dict[str, str] | None = None) -> None:
        self._environ = environ

    def lock_file(self, name: str) -> Path | None:  # noqa: ARG002 (the SecretStore signature)
        """None: nobody writes here."""
        return None

    def get(self, name: str) -> str | None:
        """Value of environment variable ``name``."""
        source = os.environ if self._environ is None else self._environ
        return source.get(name)

    def set(self, name: str, value: str) -> None:  # noqa: ARG002 (the SecretStore signature)
        """Not supported: environment secrets are provided by the host."""
        raise SecretNotStoredError("the environment is read-only")


class CredManStore:
    """Windows Credential Manager through ``keyring`` (service = secret name).

    It has no "write only when absent" of its own. The lock files in ``lock_dir`` give it one among the
    programs that use the same folder; without a folder only the threads of one resolver take turns.
    """

    scheme = "credman"

    def __init__(self, lock_dir: Path | None = None) -> None:
        self._lock_dir = lock_dir

    def lock_file(self, name: str) -> Path | None:
        """A file in ``lock_dir``."""
        return None if self._lock_dir is None else self._lock_dir / f"credman-{_file_name(name)}.lock"

    def get(self, name: str) -> str | None:
        """Read the credential (needs an interactive logon session)."""
        import keyring

        return keyring.get_password(name, KEYRING_USERNAME)

    def set(self, name: str, value: str) -> None:
        """Write the credential."""
        import keyring

        keyring.set_password(name, KEYRING_USERNAME, value)


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> _DataBlob:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    """CryptProtectData / CryptUnprotectData (current-user scope)."""
    if sys.platform != "win32":
        raise SecretUnavailableError("DPAPI is only available on Windows")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    source = _blob(data)
    result = _DataBlob()
    func = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = func(ctypes.byref(source), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(result))
    if not ok:
        raise SecretUnavailableError(f"DPAPI {'protect' if protect else 'unprotect'} failed: {ctypes.GetLastError()}")
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(result.pbData)


def _file_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in name)


class DpapiFileStore:
    """One DPAPI-encrypted file per secret under ``directory``."""

    scheme = "dpapi"

    def __init__(self, directory: Path) -> None:
        self._dir = directory

    def _path(self, name: str) -> Path:
        return self._dir / f"{_file_name(name)}.bin"

    def lock_file(self, name: str) -> Path | None:
        """A file beside the secret's own, so it is as private as that and no other store shares it."""
        return self._dir / f"{_file_name(name)}.lock"

    def get(self, name: str) -> str | None:
        """Decrypt the secret file (only the same Windows user can)."""
        try:
            data = self._path(name).read_bytes()
        except FileNotFoundError:
            return None
        try:
            return _dpapi(data, protect=False).decode("utf-8")
        except UnicodeDecodeError:  # not passed on: the error object holds the secret's bytes
            raise SecretUnavailableError(f"secret {name!r} is not text") from None

    def set(self, name: str, value: str) -> None:
        """Encrypt and atomically write the secret file. Whatever fails, the old one stays and nothing else is left."""
        data = _dpapi(value.encode("utf-8"), protect=True)
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._path(name)
        tmp = path.with_name(f"{path.name}.{token_hex(8)}.tmp")
        try:
            with tmp.open("xb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())  # a power cut must not leave an empty file under the secret's name
            _replace(tmp, path)
        except BaseException:
            with suppress(OSError):
                tmp.unlink()
            raise


def _replace(source: Path, target: Path) -> None:
    """Rename over ``target``. Windows refuses that for as long as somebody has the file open, so it is tried again."""
    deadline = Deadline.after(REPLACE_WAIT_S)
    while True:
        try:
            source.replace(target)
            return
        except PermissionError:
            if deadline.expired:
                raise
        sleep(DEFAULT_POLL_S)


class SecretResolver:
    """Resolve references against the configured stores."""

    def __init__(self, stores: list[SecretStore]) -> None:
        self._stores = {s.scheme: s for s in stores}
        self._writing = threading.Lock()

    def find(self, ref: str) -> str | None:
        """The secret, or None when, and only when, its store has none.

        One that is there but cannot be read raises, as the store does: ``SecretUnavailableError``,
        an ``OSError`` or the credential manager's own error.
        """
        store, name = self._store_of(ref)
        return store.get(name)

    def resolve(self, ref: str) -> str:
        """Return the secret value or raise ``SecretUnavailableError``."""
        value = self.find(ref)
        if value is None:
            raise SecretUnavailableError(f"secret {ref!r} is not set")
        return value

    def store(self, ref: str, value: str) -> None:
        """Write ``value`` to the store named by ``ref``'s scheme.

        Raises what the store raises, or ``SecretNotStoredError`` when another writer does not finish.
        """
        store, name = self._store_of(ref)
        with self._only_writer(store, name):
            store.set(name, value)

    def store_new(self, ref: str, value: str) -> tuple[str, bool]:
        """Write ``value`` only when the store has nothing under ``ref``.

        Returns what the store holds now, and whether this call wrote it. The look, the writing and
        the reading back are one step for every program that uses the store (``lock_file``), so of
        two that start together one writes. A secret that is there but cannot be read raises as in
        ``find``, and stays; when nothing could be written it is a ``SecretNotStoredError``.
        """
        store, name = self._store_of(ref)
        with self._only_writer(store, name):
            held = store.get(name)
            if held is not None:
                return held, False
            try:
                store.set(name, value)
            except SecretNotStoredError:
                raise
            except Exception as exc:  # noqa: BLE001 (each store fails in its own way; its text is not passed on)
                raise SecretNotStoredError(error_kind(exc)) from None
            if store.get(name) != value:
                raise SecretNotStoredError("the store did not keep it")
            return value, True

    def _store_of(self, ref: str) -> tuple[SecretStore, str]:
        scheme, name = parse_ref(ref)
        store = self._stores.get(scheme)
        if store is None:
            raise SecretUnavailableError(f"no store configured for scheme {scheme!r}")
        return store, name

    @contextmanager
    def _only_writer(self, store: SecretStore, name: str) -> Generator[None, None, None]:
        """One thread and one program at a time, both waited for under one deadline."""
        deadline = Deadline.after(WRITE_WAIT_S)
        if not self._writing.acquire(timeout=deadline.remaining()):
            raise SecretNotStoredError("timed out: another thread is still writing")
        try:
            with ExitStack() as held:
                path = store.lock_file(name)
                if path is not None:
                    _enter(held, path, deadline)
                yield
        finally:
            self._writing.release()


def _enter(held: ExitStack, path: Path, deadline: Deadline) -> None:
    """Take the lock into ``held``. Only its own errors are translated, not those of the block it guards."""
    try:
        held.enter_context(file_lock(path, deadline))
    except WaitTimeoutError:
        raise SecretNotStoredError("timed out: another program is still writing") from None
    except OSError as exc:
        raise SecretNotStoredError(f"the lock failed: {error_kind(exc)}") from None


def default_resolver(data_dir: Path) -> SecretResolver:
    """Env always; DPAPI + Credential Manager on Windows."""
    stores: list[SecretStore] = [EnvStore()]
    if sys.platform == "win32":
        stores.append(DpapiFileStore(data_dir / "secrets"))
        stores.append(CredManStore(lock_dir=data_dir / "secrets"))
    return SecretResolver(stores)
