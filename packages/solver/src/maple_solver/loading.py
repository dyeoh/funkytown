"""One model, loaded once: in the background at start, or on first use (ADR-0008).

A heavy model is loaded by ``ModelSlot.preload`` on a thread of its own, so the
bot thread never pays for it. A caller that needs the model before the load has
finished waits for it, up to its deadline. A load that fails gives ``NoModel``
with the reason, never an exception, and is not tried again.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Generic, TypeVar

from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, Clock, Deadline

from .manifest import ModelError, ModelFault, NoModel

log = get_logger(__name__)

ModelT = TypeVar("ModelT")
PRELOAD_WAIT_S = 600.0  # the preload thread waits this long for a load another caller started


def describe(error: BaseException) -> str:
    """The text of ``error`` as a reason for "no model": its message, or its type when it has none."""
    return str(error).strip() or type(error).__name__


class ModelSlot(Generic[ModelT]):
    """Holds one model, loaded at most once.

    ``load`` builds the model and raises when it cannot; ``on_load`` (optional)
    hears the outcome of the one load, with its duration in seconds. It is told
    by the thread that loaded, after the outcome is kept and the lock is let go:
    it may ask the slot for the model, and if it raises, that is logged and the
    model stays loaded.
    """

    def __init__(
        self,
        model_id: str,
        load: Callable[[], ModelT],
        *,
        on_load: Callable[[ModelT | NoModel, float], None] | None = None,
        clock: Clock = SYSTEM_CLOCK,
    ) -> None:
        self.model_id = model_id
        self._load = load
        self._on_load = on_load
        self._clock = clock
        self._lock = threading.Lock()  # held for the whole load: a second caller waits for the first
        self._result: ModelT | NoModel | None = None

    def preload(self) -> threading.Thread:
        """Start the load on a daemon thread and return the thread."""
        thread = threading.Thread(
            target=self.get, args=(Deadline.after(PRELOAD_WAIT_S, self._clock),), name=f"{self.model_id}-model-load"
        )
        thread.daemon = True
        thread.start()
        return thread

    def get(self, deadline: Deadline) -> ModelT | NoModel:
        """The model, loading it first if nobody has; ``NoModel`` if it cannot be used.

        When another thread is loading it, this waits until ``deadline`` and then
        gives ``NoModel`` with the fault ``LOADING`` (not remembered: a later call
        gets the model once it is there).
        """
        waited_s = deadline.remaining()
        if not self._lock.acquire(timeout=waited_s):
            return NoModel(self.model_id, ModelFault.LOADING, f"still loading after {waited_s:.1f} s")
        load_s: float | None = None
        try:
            if self._result is None:
                self._result, load_s = self._load_once()
            result = self._result
        finally:
            self._lock.release()
        if load_s is not None:
            self._tell(result, load_s)
        return result

    def loaded(self) -> ModelT | NoModel | None:
        """The outcome of the load without waiting: None while nobody has finished loading."""
        return self._result

    def _load_once(self) -> tuple[ModelT | NoModel, float]:
        started = self._clock.now()
        result = self._attempt()
        load_s = self._clock.now() - started
        if isinstance(result, NoModel):
            log.warning("solver.model_unavailable", model=self.model_id, fault=str(result.fault), detail=result.detail)
        else:
            log.info("solver.model_loaded", model=self.model_id, load_s=round(load_s, 2))
        return result, load_s

    def _tell(self, result: ModelT | NoModel, load_s: float) -> None:
        if self._on_load is None:
            return
        try:
            self._on_load(result, load_s)
        except Exception:  # a listener's fault must not cost the caller its model
            log.exception("solver.model_listener_failed", model=self.model_id)

    def _attempt(self) -> ModelT | NoModel:
        try:
            return self._load()
        except ModelError as error:
            return NoModel(self.model_id, error.fault, describe(error))
        except Exception as error:  # whatever is wrong with the files: no model, never a crash (ADR-0008)
            log.exception("solver.model_load_failed", model=self.model_id)
            return NoModel(self.model_id, ModelFault.UNREADABLE, describe(error))
