"""The held-key guard: every key press goes through it, so it always knows what to let go.

Two kinds of key are kept apart:

- **Step keys** (``down``, ``up``, ``held``): pressed and released within one
  action. The guard remembers them only to be able to release them.
- **Holds** (``hold``, ``release``): keys the routine keeps down for a long
  time, such as an attack key held while mobbing. The guard remembers the
  *wish* to have them down, so it can lift them around a buff or a rune
  (``suspended``) and press them again afterwards.

``release_all`` is the stop: everything up, every wish forgotten, and a
suspension that is still open presses nothing when it ends (ADR-0003).

The guard's lock protects its bookkeeping only. It is never held while the
backend is called, so a stop from another thread is not kept waiting by a
slow driver. The price is that a stop can arrive between a key being
recorded and its key-down being sent; so every key-down is followed by a
look at whether a stop came meanwhile, and if one did the key goes up
again at once. ``release_all``, ``sweep`` and ``up`` may come from any
thread; the holds (``hold``, ``release``, ``suspend``, ``resume``) belong to
the one thread that runs the routine.
"""

from __future__ import annotations

import threading
from collections.abc import Generator, Iterable
from contextlib import contextmanager

from maple_core.logging import get_logger

from .backend import InputBackend, InputBackendError
from .keys import Key, known_keys
from .keystate import KeyState

log = get_logger(__name__)


class KeyGuard:
    """Sends key events through a backend and tracks which keys are down because of it."""

    def __init__(self, backend: InputBackend, key_state: KeyState | None = None) -> None:
        self._backend = backend
        self._key_state = key_state
        self._lock = threading.Lock()
        self._down: set[Key] = set()  # step keys this guard has pressed and not yet released
        self._holds: set[Key] = set()  # keys the routine wants down for a long time
        self._suspend_depth = 0  # open suspensions; the holds are lifted while it is above 0
        self._epoch = 0  # grows with every release_all
        self._suspended_at_epoch = 0  # the epoch when the outermost suspension began
        self._backend_failing = False  # a key-down failed and none has succeeded since

    # --- what is down ---------------------------------------------------------------------

    @property
    def down_keys(self) -> frozenset[Key]:
        """The step keys that are down because of this guard."""
        with self._lock:
            return frozenset(self._down)

    @property
    def holds(self) -> frozenset[Key]:
        """The keys the routine wants held (down unless suspended)."""
        with self._lock:
            return frozenset(self._holds)

    @property
    def suspended_now(self) -> bool:
        """True while a suspension is open."""
        with self._lock:
            return self._suspend_depth > 0

    # --- step keys ------------------------------------------------------------------------

    def down(self, key: Key) -> None:
        """Put ``key`` down. Raises ``InputBackendError`` if the backend cannot; then it is not tracked."""
        with self._lock:
            epoch, added = self._epoch, key not in self._down
            self._down.add(key)
        try:
            self._press(key, epoch)
        except InputBackendError:
            with self._lock:
                if added and self._epoch == epoch:
                    self._down.discard(key)
            raise

    def up(self, key: Key) -> bool:
        """Let ``key`` up, whether or not this guard pressed it. False if the backend failed.

        A failure is logged and not raised, so an ``up`` in a ``finally`` never
        hides the error that led there. The key then stays tracked and the
        next ``release_all`` tries again.
        """
        if not self._send_up(key):
            return False
        with self._lock:
            self._down.discard(key)
        return True

    @contextmanager
    def held(self, key: Key) -> Generator[None]:
        """Hold ``key`` down for the length of a ``with`` block; it is released however the block ends."""
        self.down(key)
        try:
            yield
        finally:
            self.up(key)

    # --- holds ----------------------------------------------------------------------------

    def hold(self, key: Key, *, send: bool = True) -> None:
        """Keep ``key`` down from now on. With ``send=False`` only the wish is recorded.

        Raises ``InputBackendError`` if the backend cannot put it down; then it is not a hold.
        """
        with self._lock:
            epoch, added = self._epoch, key not in self._holds
            self._holds.add(key)
        if not send:
            return
        try:
            self._press(key, epoch)
        except InputBackendError:
            with self._lock:
                if added and self._epoch == epoch:
                    self._holds.discard(key)
            raise

    def release(self, key: Key) -> bool:
        """Stop keeping ``key`` down and let it up. False if the backend failed (it is then tracked as down)."""
        with self._lock:
            self._holds.discard(key)
        return self._lift(key)

    def release_holds(self) -> int:
        """Let every hold up, forget them all and close any suspension. Returns how many were let up."""
        with self._lock:
            keys = tuple(self._holds)
            self._holds.clear()
            self._suspend_depth = 0
        return sum(self._lift(key) for key in keys)

    def suspend(self) -> bool:
        """Lift the holds until the matching ``resume``; nests. True if this call let keys up."""
        with self._lock:
            outermost = self._suspend_depth == 0
            self._suspend_depth += 1
            keys = tuple(self._holds) if outermost else ()
            if outermost:
                self._suspended_at_epoch = self._epoch
        for key in keys:
            self._send_up(key)
        return bool(keys)

    def resume(self, *, send: bool = True) -> bool:
        """Close one suspension. When the last one closes, the holds still wanted go down again.

        Nothing is pressed if ``release_all`` ran while suspended: a stop is
        not undone by the code it interrupted. Returns True if keys were pressed.
        """
        with self._lock:
            if self._suspend_depth == 0:
                return False
            self._suspend_depth -= 1
            epoch = self._epoch
            stopped = epoch != self._suspended_at_epoch
            keys = tuple(self._holds) if self._suspend_depth == 0 and send and not stopped else ()
        for key in keys:
            if not self._press(key, epoch):
                break  # a stop arrived while the holds were going down again
        return bool(keys)

    @contextmanager
    def suspended(self) -> Generator[None]:
        """Lift the holds for the length of a ``with`` block (around a buff or a rune)."""
        self.suspend()
        try:
            yield
        finally:
            self.resume()

    # --- letting go -----------------------------------------------------------------------

    def release_all(self, *, sweep: bool = False) -> int:
        """The stop: every key this guard has down goes up and every hold is forgotten.

        With ``sweep`` the keys Windows still reports down are let up as
        well (see ``sweep``). Returns how many key-up events were sent.
        """
        with self._lock:
            lifted = self._suspend_depth > 0
            keys: set[Key] = set(self._down) if lifted else self._down | self._holds
            self._down.clear()
            self._holds.clear()
            self._suspend_depth = 0  # a suspension still open has nothing left to press when it ends
            self._epoch += 1
        sent = sum(self._lift(key) for key in keys)
        if sweep:
            sent += len(self.sweep())
        log.info("input.released_all", key_count=sent, swept=sweep)
        return sent

    def sweep(self, keys: Iterable[Key] | None = None) -> tuple[Key, ...]:
        """Let up each of ``keys`` (default: every known key) that Windows reports down; returns them.

        It catches a key that is down without the guard knowing: pressed
        before the guard existed, or by code that went around it. Holds are
        not forgotten: a later ``resume`` or ``hold`` presses them again.
        Windows reports the keys of the whole desktop session, so a key a
        person is holding is let up too. Without a key state nothing is swept.
        """
        if self._key_state is None:
            return ()
        found = tuple(key for key in (keys if keys is not None else known_keys()) if self._key_state.is_down(key))
        with self._lock:
            untracked = tuple(key for key in found if key not in self._down and key not in self._holds)
        for key in untracked:
            log.warning("input.swept_key", key=key.name)
        return tuple(key for key in found if self._lift(key))

    # --- the backend ----------------------------------------------------------------------

    def _lift(self, key: Key) -> bool:
        """Send a key-up and untrack the key; a key that could not be let up stays tracked as down."""
        sent = self._send_up(key)
        with self._lock:
            if sent:
                self._down.discard(key)
            else:
                self._down.add(key)
        return sent

    def _press(self, key: Key, epoch: int) -> bool:
        """Send a key-down recorded at ``epoch``. False, and the key up again, if a stop came meanwhile."""
        self._send_down(key)
        with self._lock:
            stopped = self._epoch != epoch
        if stopped:
            self._send_up(key)
        return not stopped

    def _send_down(self, key: Key) -> None:
        try:
            self._backend.key_down(key)
        except InputBackendError:
            if not self._backend_failing:  # once per streak, not once per key
                log.exception("input.backend_failed", backend=self._backend.name, key=key.name)
            self._backend_failing = True
            raise
        self._backend_failing = False

    def _send_up(self, key: Key) -> bool:
        try:
            self._backend.key_up(key)
        except InputBackendError as error:
            log.warning("input.key_up_failed", backend=self._backend.name, key=key.name, error=str(error))
            return False
        return True
