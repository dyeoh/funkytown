"""Secret references and stores (ADR-0006).

Settings never contain secrets, only references::

    "dpapi:twilio_auth_token"      DPAPI-encrypted file (primary on headless VMs)
    "credman:maple/twilio"         Windows Credential Manager (default on bare metal)
    "env:MAPLE_TWILIO_TOKEN"       environment variable (CI and tests)

Why both: Credential Manager is tied to an interactive logon session and can
fail when the agent runs as a scheduled task on a headless VM, while DPAPI
(user scope) works for that service account without a session.
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Protocol

from .errors import SecretUnavailableError

SCHEMES = ("dpapi", "credman", "env")
KEYRING_USERNAME = "maple"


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
        """The secret, or None if it is not set."""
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
    ok = func(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result))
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
        path = self._path(name)
        if not path.exists():
            return None
        return _dpapi(path.read_bytes(), protect=False).decode("utf-8")

    def set(self, name: str, value: str) -> None:
        """Encrypt and atomically write the secret file."""
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._path(name)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(_dpapi(value.encode("utf-8"), protect=True))
        tmp.replace(path)


class SecretResolver:
    """Resolve references against the configured stores."""

    def __init__(self, stores: list[SecretStore]) -> None:
        self._stores = {s.scheme: s for s in stores}

    def resolve(self, ref: str) -> str:
        """Return the secret value or raise ``SecretUnavailableError``."""
        scheme, name = parse_ref(ref)
        store = self._stores.get(scheme)
        if store is None:
            raise SecretUnavailableError(f"no store configured for scheme {scheme!r}")
        value = store.get(name)
        if value is None:
            raise SecretUnavailableError(f"secret {ref!r} is not set")
        return value

    def store(self, ref: str, value: str) -> None:
        """Write ``value`` to the store named by ``ref``'s scheme."""
        scheme, name = parse_ref(ref)
        store = self._stores.get(scheme)
        if store is None:
            raise SecretUnavailableError(f"no store configured for scheme {scheme!r}")
        store.set(name, value)


def default_resolver(data_dir: Path) -> SecretResolver:
    """Env always; DPAPI + Credential Manager on Windows."""
    stores: list[SecretStore] = [EnvStore()]
    if sys.platform == "win32":
        stores.append(DpapiFileStore(data_dir / "secrets"))
        stores.append(CredManStore())
    return SecretResolver(stores)
