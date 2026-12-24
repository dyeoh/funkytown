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
import hashlib
import os
import sys
import threading
from collections.abc import Generator
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path
from typing import Protocol

from .errors import SecretUnavailableError

SCHEMES = ("dpapi", "credman", "env")
KEYRING_USERNAME = "maple"
CRYPTPROTECT_UI_FORBIDDEN = 0x1  # fail rather than open a prompt that nobody is there to answer
WRITE_WAIT_S = 5.0  # for another program, or another thread, to finish writing a secret
MUTEX_ACQUIRED = frozenset({0x00, 0x80})  # WAIT_OBJECT_0, and WAIT_ABANDONED: its holder has died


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

    def get(self, name: str) -> str | None:
        """Value of environment variable ``name``."""
        source = os.environ if self._environ is None else self._environ
        return source.get(name)

    def set(self, name: str, value: str) -> None:  # noqa: ARG002 (the SecretStore signature)
        """Not supported: environment secrets are provided by the host."""
        raise SecretUnavailableError(f"env secret {name!r} is read-only")


class CredManStore:
    """Windows Credential Manager through ``keyring`` (service = secret name)."""

    scheme = "credman"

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


class DpapiFileStore:
    """One DPAPI-encrypted file per secret under ``directory``."""

    scheme = "dpapi"

    def __init__(self, directory: Path) -> None:
        self._dir = directory

    def _path(self, name: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
        return self._dir / f"{safe}.bin"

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
        """Encrypt and atomically write the secret file."""
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._path(name)
        tmp = path.with_suffix(".tmp")
        with tmp.open("wb") as file:
            file.write(_dpapi(value.encode("utf-8"), protect=True))
            file.flush()
            os.fsync(file.fileno())  # a power cut must not leave an empty file under the secret's name
        tmp.replace(path)


@contextmanager
def _machine_lock(name: str) -> Generator[None, None, None]:
    """Hold a named mutex, so that one program on this Windows machine at a time is in the block.

    Elsewhere it does nothing: the stores that can be written are Windows'.
    """
    if sys.platform != "win32":
        yield
        return
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.ReleaseMutex.argtypes = kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    mutex = kernel32.CreateMutexW(None, False, f"Global\\{name}")  # Global: in every logon session
    if not mutex:
        raise SecretUnavailableError(f"the lock for writing secrets cannot be had: {ctypes.get_last_error()}")
    try:
        if kernel32.WaitForSingleObject(mutex, int(WRITE_WAIT_S * 1000)) not in MUTEX_ACQUIRED:
            raise SecretUnavailableError("another program is still writing this secret")
        try:
            yield
        finally:
            kernel32.ReleaseMutex(mutex)
    finally:
        kernel32.CloseHandle(mutex)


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
        """Write ``value`` to the store named by ``ref``'s scheme."""
        store, name = self._store_of(ref)
        with self._only_writer(ref):
            store.set(name, value)

    def store_new(self, ref: str, value: str) -> bool:
        """Write ``value`` only when the store has nothing under ``ref``; False when it has.

        The look and the writing are one step for every resolver on the machine, so of two programs
        that start together one writes. A secret that is there but cannot be read raises, and stays.
        """
        store, name = self._store_of(ref)
        with self._only_writer(ref):
            if store.get(name) is not None:
                return False
            store.set(name, value)
            return True

    def _store_of(self, ref: str) -> tuple[SecretStore, str]:
        scheme, name = parse_ref(ref)
        store = self._stores.get(scheme)
        if store is None:
            raise SecretUnavailableError(f"no store configured for scheme {scheme!r}")
        return store, name

    @contextmanager
    def _only_writer(self, ref: str) -> Generator[None, None, None]:
        if not self._writing.acquire(timeout=WRITE_WAIT_S):
            raise SecretUnavailableError("another thread is still writing a secret")
        try:
            with _machine_lock(f"maple-secret-{hashlib.sha256(ref.encode()).hexdigest()}"):
                yield
        finally:
            self._writing.release()


def default_resolver(data_dir: Path) -> SecretResolver:
    """Env always; DPAPI + Credential Manager on Windows."""
    stores: list[SecretStore] = [EnvStore()]
    if sys.platform == "win32":
        stores.append(DpapiFileStore(data_dir / "secrets"))
        stores.append(CredManStore())
    return SecretResolver(stores)
