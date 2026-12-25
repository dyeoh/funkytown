"""The capture service: runs one backend, turns its images into frames and keeps it healthy.

Two stages (ADR-0003). The backend's callback thread only checks an image
and hands it over; the worker thread converts it, publishes it and looks
after the session. A slow consumer or a slow conversion can therefore never
stall the capture library.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import cv2
from maple_contracts.api.v1.events import FrameStats
from maple_contracts.api.v1.status import CaptureInfo
from maple_core.bus import EventBus
from maple_core.errors import AbortedError
from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, FakeClock, sleep

from ..frames import Frame, FrameBuffer, as_image
from .backend import CaptureBackend, ClientGeometry, RawImage
from .stats import CaptureSnapshot, CaptureStats
from .unwritten import MAX_STREAK, UnwrittenGate

log = get_logger(__name__)

BackendFactory = Callable[[], CaptureBackend | None]  # None: there is no source yet (no game window)
NO_BACKEND = "none"
WORKER_NAME = "capture-worker"
JOIN_TIMEOUT_S = 5.0


class FrameTracker(Protocol):
    """Something that follows the frames on the capture worker (the minimap tracker).

    It is called after a frame is published, so readers of the buffer are
    never kept waiting by it. It must be quick: while it runs, the next image
    waits in the service's single slot.
    """

    def on_frame(self, frame: Frame, session: int) -> None:
        """A frame was published; it came from capture session ``session``."""
        ...

    def on_idle(self, *, capturing: bool) -> None:
        """A turn passed without a frame; ``capturing`` is False while there is no client area."""
        ...


@dataclass(frozen=True, slots=True)
class CaptureSettings:
    """Timings of the capture service."""

    health_poll_s: float = 0.1  # how long the worker waits for an image before it looks at the backend
    # No image for this long while the window is visible: start a new session, in case this
    # one died. It must be long: WGC delivers an image only when the window is redrawn, so a
    # static screen (a launcher, a loading screen) is silent and healthy. At 2 s the session
    # was restarted every 2 s while the game launched (Maple2, 2026-12-14).
    stall_s: float = 30.0
    retry_s: float = 1.0  # pause between attempts to open a source
    report_every_s: float = 60.0


class CaptureService:  # private-methods: 14 (over the cap before it was set; split, do not grow)
    """Publishes frames from one backend into a ``FrameBuffer``.

    ``open_backend`` is called whenever there is no running backend; it
    returns a new one, or None while there is nothing to capture. ``start``
    runs the worker on its own thread; tests drive ``step`` directly.
    """

    def __init__(
        self,
        open_backend: BackendFactory,
        buffer: FrameBuffer,
        *,
        bus: EventBus | None = None,
        clock: Clock = SYSTEM_CLOCK,
        settings: CaptureSettings | None = None,
        trackers: Sequence[FrameTracker] = (),
    ) -> None:
        self._open_backend = open_backend
        self._buffer = buffer
        self._bus = bus
        self._clock = clock
        self._settings = settings or CaptureSettings()
        self._stats = CaptureStats(self._settings.report_every_s, clock)
        self._abort = AbortToken()
        self._thread: threading.Thread | None = None
        self._handed = threading.Condition()
        self._slot: tuple[RawImage, float] | None = None
        self._overrun = 0
        self._gate = UnwrittenGate()
        self._backend: CaptureBackend | None = None
        self._geometry: ClientGeometry | None = None
        self._last_image_at = clock.now()
        self._last_poll_at = clock.now()
        self._counted = (0, 0)  # unwritten and overrun totals already given to the statistics
        self._waiting_for_source = False
        self._sessions = 0
        self._failed_starts = 0  # in a row: a window that exists but cannot be captured yet
        self._trackers = tuple(trackers)
        self._failing_trackers: set[int] = set()  # those whose last call raised: one report per streak

    # --- what readers see -------------------------------------------------------------

    @property
    def geometry(self) -> ClientGeometry | None:
        """The client area as last measured, or None while it cannot be."""
        return self._geometry

    @property
    def snapshot(self) -> CaptureSnapshot | None:
        """The last finished statistics window."""
        return self._stats.snapshot

    @property
    def sessions(self) -> int:
        """How many capture sessions have been started: a change means the source was reopened."""
        return self._sessions

    @property
    def unwritten_dropped(self) -> int:
        """Images dropped as unwritten since the service was created."""
        return self._gate.dropped

    @property
    def backend_name(self) -> str:
        """The running backend's name, or ``none``."""
        backend = self._backend
        return backend.name if backend else NO_BACKEND

    def info(self) -> CaptureInfo:
        """The capture part of the status snapshot."""
        geometry, snapshot = self._geometry, self._stats.snapshot
        return CaptureInfo.model_validate(
            {
                "backend": self.backend_name,
                "client_size": (geometry.width, geometry.height) if geometry else None,
                "fps": snapshot.images_per_s if snapshot else 0.0,
                "p95_latency_ms": snapshot.age_ms_p95 if snapshot else 0.0,
            }
        )

    # --- lifecycle --------------------------------------------------------------------

    def start(self) -> None:
        """Run the worker on its own thread (no effect if it is running)."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._abort.reset()
        self._thread = threading.Thread(target=self._run, name=WORKER_NAME, daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = JOIN_TIMEOUT_S) -> bool:
        """Stop the worker and release the backend; False when the worker has not ended within ``timeout_s``."""
        self._abort.fire("capture service stopped")
        with self._handed:
            self._handed.notify_all()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout_s)
        self._release()
        return thread is None or not thread.is_alive()

    def _run(self) -> None:
        try:
            while not self._abort.fired:
                self._guarded_step()
        except AbortedError:
            pass
        finally:
            self._release()

    def _guarded_step(self) -> None:
        """One turn that cannot end the worker: an unexpected error costs the session, not the capture."""
        try:
            self.step()
        except AbortedError:
            raise
        except Exception:
            log.exception("capture.turn_failed")
            self._release()
            sleep(self._settings.retry_s, self._abort, self._clock)

    # --- one turn of the worker -------------------------------------------------------

    def step(self) -> None:
        """One turn: make sure a backend runs, publish an image if one arrived, check health."""
        backend = self._ensure_backend()
        if backend is None:
            self._track(None)
            sleep(self._settings.retry_s, self._abort, self._clock)
            return
        handed = self._take(self._settings.health_poll_s)
        self._track(self._publish(*handed) if handed is not None else None)
        self._check_health(backend)
        self._report(backend)

    def _ensure_backend(self) -> CaptureBackend | None:
        if self._backend is not None:
            return self._backend
        backend = self._open()
        if backend is None:
            if not self._waiting_for_source:
                log.info("capture.source_missing")
            self._waiting_for_source = True
            return None
        if not self._started(backend):
            return None
        now = self._clock.now()
        self._backend, self._last_image_at, self._last_poll_at = backend, now, now
        self._geometry = backend.poll().geometry
        self._waiting_for_source = False
        self._sessions += 1
        geometry = self._geometry
        log.info(
            "capture.session_started",
            backend=backend.name,
            width_px=geometry.width if geometry else 0,
            height_px=geometry.height if geometry else 0,
            failed_start_count=self._failed_starts,
        )
        self._failed_starts = 0
        return backend

    def _open(self) -> CaptureBackend | None:
        try:
            return self._open_backend()
        except Exception:
            log.exception("capture.open_failed")
            return None

    def _started(self, backend: CaptureBackend) -> bool:
        """Start ``backend``; False (and the backend stopped) if it cannot start or the service was stopped."""
        try:
            if not self._abort.fired:  # stop() may have come while the source was being opened
                backend.start(self._hand_over)
                return True
        except Exception as error:  # noqa: BLE001 (any failure to start means: try again)
            # A game window exists for about 20 s before it can be captured (Maple2,
            # 2026-12-14), and the service retries every second: say so once, not each time.
            if self._failed_starts == 0:
                log.warning("capture.start_failed", backend=backend.name, error=str(error))
            self._failed_starts += 1
        self._stop_backend(backend)
        return False

    def _hand_over(self, raw: RawImage) -> None:
        """The backend's sink, on its thread: reject an unwritten image, else leave it for the worker."""
        if self._gate.rejects(raw.pixels):
            return
        with self._handed:
            if self._slot is not None:
                self._overrun += 1
            self._slot = (raw, self._clock.now())
            self._handed.notify()

    def _take(self, timeout: float) -> tuple[RawImage, float] | None:
        with self._handed:
            if self._slot is None and not self._abort.fired:
                self._wait(timeout)
            handed, self._slot = self._slot, None
        return handed

    def _wait(self, timeout: float) -> None:
        if isinstance(self._clock, FakeClock):
            self._clock.advance(timeout)
        else:
            self._handed.wait(timeout)

    def _publish(self, raw: RawImage, handed_at: float) -> Frame:
        image = as_image(cv2.cvtColor(raw.pixels, cv2.COLOR_BGRA2BGR))
        frame = self._buffer.publish(image, raw.captured_at)
        self._stats.published(raw.captured_at, handed_at)
        self._last_image_at = self._clock.now()
        return frame

    def _track(self, frame: Frame | None) -> None:
        """Give the turn to each tracker. One that raises is reported once and costs nothing else."""
        capturing = self._backend is not None and self._geometry is not None
        for tracker in self._trackers:
            try:
                if frame is not None:
                    tracker.on_frame(frame, self._sessions)
                else:
                    tracker.on_idle(capturing=capturing)
            except Exception:
                if id(tracker) not in self._failing_trackers:
                    log.exception("capture.tracker_failed", tracker=type(tracker).__name__)
                self._failing_trackers.add(id(tracker))
            else:
                self._failing_trackers.discard(id(tracker))

    # --- health -----------------------------------------------------------------------

    def _check_health(self, backend: CaptureBackend) -> None:
        now = self._clock.now()
        if now - self._last_poll_at < self._settings.health_poll_s:
            return
        self._last_poll_at = now
        state = backend.poll()
        self._geometry = state.geometry
        if state.closed:
            log.info("capture.source_closed", backend=backend.name)
            self._release()
        elif not state.delivering:
            self._last_image_at = now  # minimised: no images are expected, so none are missing
        elif now - self._last_image_at > self._settings.stall_s:
            log.warning("capture.session_stalled", backend=backend.name, idle_s=round(now - self._last_image_at, 1))
            self._release()
        elif self._gate.streaks:
            log.warning("capture.unwritten_run", backend=backend.name, streak_count=MAX_STREAK)
            self._release()

    def _release(self) -> None:
        backend, self._backend = self._backend, None
        with self._handed:
            self._slot = None
        self._gate.reset()
        if backend is not None:
            self._stop_backend(backend)

    @staticmethod
    def _stop_backend(backend: CaptureBackend) -> None:
        try:
            backend.stop()
        except Exception:
            log.exception("capture.stop_failed", backend=backend.name)

    # --- statistics -------------------------------------------------------------------

    def _report(self, backend: CaptureBackend) -> None:
        unwritten, overrun = self._gate.dropped, self._overrun
        self._stats.dropped(unwritten=unwritten - self._counted[0], overrun=overrun - self._counted[1])
        self._counted = (unwritten, overrun)
        snapshot = self._stats.close_window(backend.name)
        if snapshot is None:
            return
        log.info(
            "capture.stats",
            backend=snapshot.backend,
            images_per_s=snapshot.images_per_s,
            age_p50_ms=snapshot.age_ms_p50,
            age_p95_ms=snapshot.age_ms_p95,
            hop_p95_ms=snapshot.hop_ms_p95,
            unwritten_count=snapshot.unwritten,
            overrun_count=snapshot.overrun,
        )
        if self._bus is not None:
            self._bus.publish(
                FrameStats(
                    ts=datetime.now(UTC),
                    backend=snapshot.backend,
                    fps=snapshot.images_per_s,
                    p95_latency_ms=snapshot.age_ms_p95,
                    dropped=snapshot.unwritten + snapshot.overrun,
                )
            )
