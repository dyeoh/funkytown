"""The capture service on a fake backend, the unwritten-image rule, statistics and recordings."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import structlog
from maple_contracts.api.v1.events import FrameStats
from maple_core.bus import EventBus
from maple_core.timing import Deadline, FakeClock, wait_until
from maple_vision.capture.backend import BackendState, ClientGeometry, FakeBackend, RawImage
from maple_vision.capture.replay import (
    FrameFolderError,
    FrameFolderWriter,
    ReplayBackend,
    read_frames,
    read_index,
)
from maple_vision.capture.service import CaptureService, CaptureSettings
from maple_vision.capture.stats import CaptureStats, percentile
from maple_vision.capture.unwritten import MAX_STREAK, UnwrittenGate, has_unwritten_pixels, tile_centres, torn_tiles
from maple_vision.frames import Frame, FrameBuffer

GEOMETRY = ClientGeometry(width=32, height=16, screen_left=100, screen_top=50, offset_x=8, offset_y=31)


def _bgra(value: int = 200, height: int = 16, width: int = 32) -> np.ndarray:
    image = np.full((height, width, 4), value, dtype=np.uint8)
    image[..., 3] = 255
    return image


def _unwritten() -> np.ndarray:
    image = _bgra()
    image[0:8, 0:16] = 0  # a tile the copy had not reached: colour and alpha both zero
    return image


class Rig:
    """A service on a fake clock with backends a test creates on demand."""

    def __init__(self, settings: CaptureSettings | None = None) -> None:
        self.clock = FakeClock(100.0)
        self.buffer = FrameBuffer()
        self.bus = EventBus(self.clock)
        self.backends: list[FakeBackend] = []
        self.available = True
        self.service = CaptureService(
            self._open, self.buffer, bus=self.bus, clock=self.clock, settings=settings or CaptureSettings()
        )

    def _open(self) -> FakeBackend | None:
        if not self.available:
            return None
        self.backends.append(FakeBackend(GEOMETRY))
        return self.backends[-1]

    @property
    def backend(self) -> FakeBackend:
        return self.backends[-1]


# --- the service ------------------------------------------------------------------------


def test_an_image_from_the_backend_becomes_a_bgr_frame_with_its_capture_time():
    rig = Rig()
    rig.service.step()  # opens the backend
    pixels = _bgra()
    pixels[..., 0], pixels[..., 1], pixels[..., 2] = 10, 20, 30
    rig.backend.emit(pixels, captured_at=99.5)
    rig.service.step()

    frame = rig.buffer.latest()
    assert frame is not None
    assert frame.seq == 1
    assert frame.captured_at == 99.5
    assert frame.image.shape == (16, 32, 3)
    assert frame.image[0, 0].tolist() == [10, 20, 30]
    assert not frame.image.flags.writeable
    assert rig.service.geometry == GEOMETRY
    assert rig.service.backend_name == "fake"


def test_no_image_no_new_frame():
    rig = Rig()
    rig.service.step()
    rig.backend.emit(_bgra(), captured_at=100.0)
    rig.service.step()
    rig.service.step()
    rig.service.step()
    assert rig.buffer.latest().seq == 1  # type: ignore[union-attr]


def test_an_unwritten_image_is_never_published():
    rig = Rig()
    rig.service.step()
    rig.backend.emit(_unwritten(), captured_at=100.0)
    rig.service.step()
    assert rig.buffer.latest() is None
    assert rig.service.unwritten_dropped == 1

    rig.backend.emit(_bgra(), captured_at=100.1)
    rig.service.step()
    assert rig.buffer.latest().seq == 1  # type: ignore[union-attr]


def test_an_image_replaced_before_the_worker_took_it_is_counted_as_overrun():
    rig = Rig(CaptureSettings(report_every_s=1.0))
    rig.service.step()
    rig.backend.emit(_bgra(1), captured_at=100.0)
    rig.backend.emit(_bgra(2), captured_at=100.1)  # the worker was busy: the first is replaced
    rig.service.step()
    assert int(rig.buffer.latest().image[0, 0, 0]) == 2  # type: ignore[union-attr]

    rig.clock.advance(1.0)
    rig.service.step()
    assert rig.service.snapshot.overrun == 1  # type: ignore[union-attr]


def test_while_there_is_no_source_the_service_keeps_trying():
    rig = Rig()
    rig.available = False
    rig.service.step()
    rig.service.step()
    assert rig.backends == []
    assert rig.service.backend_name == "none"
    assert rig.clock.now() == pytest.approx(102.0)  # two retry pauses, on the fake clock

    rig.available = True
    rig.service.step()
    assert rig.backend.started


def test_a_closed_source_is_released_and_a_new_session_opened():
    rig = Rig()
    rig.service.step()
    first = rig.backend
    first.closed = True
    rig.clock.advance(0.2)
    rig.service.step()
    assert first.stopped
    assert rig.service.backend_name == "none"

    assert rig.service.sessions == 1
    rig.service.step()
    assert rig.backend is not first
    assert rig.backend.started
    assert rig.service.sessions == 2  # readers see that the source was reopened


def test_a_static_screen_is_not_taken_for_a_dead_session():
    # WGC delivers only when the window is redrawn: ten quiet seconds on a launch screen are normal
    rig = Rig()
    rig.service.step()
    rig.backend.emit(_bgra(), captured_at=rig.clock.now())
    for _ in range(100):
        rig.service.step()
    assert not rig.backend.stopped
    assert rig.service.sessions == 1


def test_a_session_that_stops_delivering_is_restarted():
    rig = Rig(CaptureSettings(stall_s=2.0))
    rig.service.step()
    first = rig.backend
    for _ in range(19):  # 1.9 s without an image: not yet
        rig.service.step()
    assert not first.stopped
    for _ in range(3):
        rig.service.step()
    assert first.stopped

    rig.service.step()
    assert rig.backend is not first


def test_a_minimised_window_is_not_a_stall():
    rig = Rig(CaptureSettings(stall_s=2.0))
    rig.service.step()
    rig.backend.delivering = False
    rig.backend.geometry = None
    for _ in range(60):  # six seconds minimised
        rig.service.step()
    assert not rig.backend.stopped
    assert rig.service.geometry is None

    rig.backend.delivering = True  # restored: the stall clock starts from now
    for _ in range(15):
        rig.service.step()
    assert not rig.backend.stopped


def test_a_run_of_unwritten_images_restarts_the_session():
    rig = Rig()
    rig.service.step()
    first = rig.backend
    for _ in range(MAX_STREAK + 1):
        first.emit(_unwritten(), captured_at=100.0)
    rig.clock.advance(0.2)
    rig.service.step()
    assert first.stopped


def test_a_factory_that_fails_is_retried_not_fatal():
    rig = Rig()

    def broken() -> FakeBackend | None:
        raise OSError("capture could not start")

    service = CaptureService(broken, rig.buffer, clock=rig.clock)
    service.step()
    service.step()
    assert service.backend_name == "none"


def test_a_backend_that_cannot_start_is_stopped_and_another_is_tried():
    rig = Rig()

    class Unstartable(FakeBackend):
        def start(self, sink: object) -> None:
            raise OSError("the window closed while the session was being created")

    first, second = Unstartable(GEOMETRY), Unstartable(GEOMETRY)
    queue: list[FakeBackend] = [first, second, FakeBackend(GEOMETRY)]
    service = CaptureService(lambda: queue.pop(0), rig.buffer, clock=rig.clock)
    with structlog.testing.capture_logs() as logs:
        service.step()
        assert first.stopped
        assert (service.backend_name, service.sessions) == ("none", 0)
        service.step()
        assert second.stopped
        service.step()
    assert (service.backend_name, service.sessions) == ("fake", 1)

    # a window that cannot be captured yet is retried every second: said once, not each time
    failed = [entry for entry in logs if entry["event"] == "capture.start_failed"]
    assert len(failed) == 1
    assert failed[0]["log_level"] == "warning"
    assert "window closed" in failed[0]["error"]
    started = [entry for entry in logs if entry["event"] == "capture.session_started"]
    assert started[0]["failed_start_count"] == 2


def test_a_source_opened_while_the_service_was_being_stopped_is_not_started():
    rig = Rig()
    opened: list[FakeBackend] = []

    def open_slowly() -> FakeBackend:
        service.stop()  # stop() arrives while the window is still being looked up
        opened.append(FakeBackend(GEOMETRY))
        return opened[0]

    service = CaptureService(open_slowly, rig.buffer, clock=rig.clock)
    service._ensure_backend()
    assert opened[0].stopped
    assert not opened[0].started
    assert service.backend_name == "none"


def test_an_unexpected_error_in_one_turn_costs_the_session_not_the_capture():
    rig = Rig()
    rig.service.step()
    broken = rig.backend

    def poll() -> BackendState:
        raise RuntimeError("the driver went away")

    broken.poll = poll  # type: ignore[method-assign]
    rig.clock.advance(0.2)
    rig.service._guarded_step()
    assert broken.stopped
    assert rig.service.backend_name == "none"

    rig.service._guarded_step()  # the worker is still turning: a new session
    assert rig.backend is not broken
    rig.backend.emit(_bgra(), captured_at=rig.clock.now())
    rig.service._guarded_step()
    assert rig.buffer.latest() is not None


def test_statistics_are_published_once_a_window_and_reported_in_the_status():
    rig = Rig(CaptureSettings(report_every_s=60.0, stall_s=10.0))
    events = rig.bus.subscribe_queue(FrameStats)
    rig.service.step()
    for _ in range(30):
        rig.backend.emit(_bgra(), captured_at=rig.clock.now() - 0.02)  # each image is 20 ms old
        rig.service.step()
        rig.clock.advance(2.0)
    assert rig.service.snapshot is None  # the window is not over yet
    rig.backend.emit(_unwritten(), captured_at=rig.clock.now())
    rig.service.step()

    snapshot = rig.service.snapshot
    assert snapshot is not None
    assert snapshot.backend == "fake"
    assert snapshot.images_per_s == pytest.approx(0.5, abs=0.05)
    assert snapshot.age_ms_p50 == pytest.approx(20.0, abs=0.5)
    assert snapshot.hop_ms_p95 == 0.0
    assert (snapshot.unwritten, snapshot.overrun) == (1, 0)

    event = events.get(timeout=0.1)
    assert isinstance(event, FrameStats)
    assert (event.backend, event.fps) == ("fake", snapshot.images_per_s)

    info = rig.service.info()
    assert (info.backend, info.client_size, info.fps) == ("fake", (32, 16), snapshot.images_per_s)


def test_the_worker_thread_publishes_and_stops_cleanly():
    buffer = FrameBuffer()
    backends: list[FakeBackend] = []

    def open_backend() -> FakeBackend:
        backends.append(FakeBackend(GEOMETRY))
        return backends[-1]

    service = CaptureService(open_backend, buffer, settings=CaptureSettings(health_poll_s=0.01))
    service.start()
    service.start()  # a second start is ignored
    wait_until(lambda: bool(backends) and backends[0].started, Deadline.after(2.0))
    backends[0].emit(_bgra(), captured_at=0.0)
    assert buffer.wait_newer(0, Deadline.after(2.0)) is not None
    service.stop()
    assert backends[0].stopped
    assert service.backend_name == "none"


def test_before_anything_ran_the_status_says_no_backend():
    info = Rig().service.info()
    assert (info.backend, info.client_size, info.fps) == ("none", None, 0.0)


# --- the unwritten-image rule -----------------------------------------------------------


def test_zero_alpha_in_part_of_the_image_is_unwritten_but_all_or_none_is_not():
    assert has_unwritten_pixels(_unwritten())
    assert not has_unwritten_pixels(_bgra())
    transparent = _bgra()
    transparent[..., 3] = 0  # a window that is transparent throughout: its own convention
    assert not has_unwritten_pixels(transparent)
    assert not has_unwritten_pixels(np.zeros((0, 0, 4), dtype=np.uint8))


def test_unwritten_images_are_dropped_but_never_more_than_the_limit_in_a_row():
    gate = UnwrittenGate()
    verdicts = [gate.rejects(_unwritten()) for _ in range(MAX_STREAK + 2)]
    assert verdicts == [True] * MAX_STREAK + [False, True]
    assert gate.dropped == MAX_STREAK + 1
    assert gate.streaks == 1

    assert gate.rejects(_bgra()) is False
    gate.reset()
    assert (gate.streaks, gate.dropped) == (0, MAX_STREAK + 1)


def test_the_black_tile_diagnostic_tells_a_torn_tile_from_a_dark_area_and_a_fade():
    before = _bgra(200, height=64, width=64)
    centres_before = tile_centres(before, 0, 0)
    assert centres_before.shape == (8, 4)

    torn = before.copy()
    torn[8:16, 16:32, :3] = 0
    assert torn_tiles(torn, 0, 0, tile_centres(torn, 0, 0), centres_before) == 1

    faded = before.copy()
    faded[..., :3] = 0
    assert torn_tiles(faded, 0, 0, tile_centres(faded, 0, 0), centres_before) == 0
    assert torn_tiles(torn, 0, 0, tile_centres(torn, 0, 0), None) == 0

    shifted = tile_centres(before, 3, 5)  # the client area starts off the tile grid
    assert shifted.shape == (7, 3)


# --- statistics -------------------------------------------------------------------------


def test_percentiles_of_a_window():
    assert percentile([], 0.5) == 0.0
    assert percentile([5.0, 1.0, 3.0], 0.5) == 3.0
    assert percentile([float(v) for v in range(100)], 0.95) == 95.0


def test_a_window_is_closed_only_when_its_time_is_up_and_then_starts_again():
    clock = FakeClock()
    stats = CaptureStats(report_every_s=10.0, clock=clock)
    clock.advance(0.03)
    stats.published(captured_at=0.0, handed_at=0.02)
    stats.dropped(unwritten=2, overrun=1)
    assert stats.close_window("wgc") is None

    clock.advance(10.0)
    first = stats.close_window("wgc")
    assert first is not None
    assert (first.unwritten, first.overrun) == (2, 1)
    assert first.age_ms_p95 == pytest.approx(30.0)
    assert first.hop_ms_p95 == pytest.approx(10.0)

    clock.advance(10.0)
    second = stats.close_window("wgc")
    assert second is not None
    assert (second.images_per_s, second.unwritten, second.age_ms_p50) == (0.0, 0, 0.0)


# --- recordings -------------------------------------------------------------------------


def _frame(seq: int, at: float) -> Frame:
    image = np.zeros((16, 32, 3), dtype=np.uint8)
    image[..., 1] = seq * 40
    return Frame(image, seq, at)


def test_a_recording_reads_back_exactly_and_only_exists_once_it_is_complete(tmp_path: Path):
    folder = tmp_path / "round"
    with FrameFolderWriter(folder) as writer:
        writer.add(_frame(1, 10.0))
        assert not folder.exists()  # still under its temporary name
        writer.add(_frame(2, 10.04))
    assert writer.frames == 2
    assert not folder.with_name("round.tmp").exists()

    frames = list(read_frames(folder))
    assert [(f.seq, f.captured_at) for f in frames] == [(1, 10.0), (2, 10.04)]
    assert np.array_equal(frames[1].image, _frame(2, 0.0).image)  # lossless
    assert [r.path.name for r in read_index(folder)] == ["000001.png", "000002.png"]


def test_an_existing_or_unfinished_or_damaged_folder_is_refused(tmp_path: Path):
    folder = tmp_path / "round"
    FrameFolderWriter(folder).close()
    with pytest.raises(FrameFolderError, match="already exists"):
        FrameFolderWriter(folder)
    with pytest.raises(FrameFolderError, match="not a finished recording"):
        read_index(tmp_path / "missing")

    (folder / "frames.jsonl").write_text('{"seq": 1}\n', encoding="utf-8")
    with pytest.raises(FrameFolderError, match=r"frames\.jsonl:1"):
        read_index(folder)
    (folder / "frames.jsonl").write_text('{"seq": 1, "captured_at": 0, "file": "gone.png"}\n', encoding="utf-8")
    with pytest.raises(FrameFolderError, match="could not read"):
        list(read_frames(folder))


def test_replay_delivers_the_frames_with_their_recorded_spacing(tmp_path: Path):
    folder = tmp_path / "round"
    with FrameFolderWriter(folder) as writer:
        for seq, at in ((1, 50.0), (2, 50.04), (3, 50.5)):
            writer.add(_frame(seq, at))

    clock = FakeClock(1000.0)
    backend = ReplayBackend(folder, clock)
    received: list[RawImage] = []
    backend.play(received.append)

    assert [raw.captured_at for raw in received] == pytest.approx([1000.0, 1000.04, 1000.5])
    assert received[0].pixels.shape == (16, 32, 4)
    assert int(received[2].pixels[0, 0, 1]) == 120
    assert int(received[2].pixels[0, 0, 3]) == 255
    assert backend.poll() == BackendState(ClientGeometry(width=32, height=16), closed=True, delivering=False)


def test_a_recording_played_through_the_service_gives_the_same_frames(tmp_path: Path):
    folder = tmp_path / "round"
    with FrameFolderWriter(folder) as writer:
        for seq in (1, 2, 3):
            writer.add(_frame(seq, 5.0 + seq / 30))

    class Opened(ReplayBackend):
        """The backend the service opens: it delivers nothing by itself, this test plays by hand."""

        def start(self, sink: object) -> None:  # a thread of its own could hand a frame over before it is stopped
            return

    clock = FakeClock()
    buffer = FrameBuffer()
    service = CaptureService(lambda: Opened(folder, clock), buffer, clock=clock)
    published: list[Frame] = []

    def sink(raw: RawImage) -> None:
        service._hand_over(raw)
        service.step()
        published.append(buffer.latest())  # type: ignore[arg-type]

    service.step()
    ReplayBackend(folder, clock).play(sink)

    assert [frame.seq for frame in published] == [1, 2, 3]
    assert all(np.array_equal(a.image, b.image) for a, b in zip(published, read_frames(folder), strict=True))


def test_an_empty_recording_finishes_at_once_and_a_started_one_can_be_stopped(tmp_path: Path):
    empty = tmp_path / "empty"
    FrameFolderWriter(empty).close()
    backend = ReplayBackend(empty)
    backend.play(lambda raw: None)
    assert backend.finished

    folder = tmp_path / "slow"
    with FrameFolderWriter(folder) as writer:
        writer.add(_frame(1, 0.0))
        writer.add(_frame(2, 60.0))  # a minute apart on the real clock
    slow = ReplayBackend(folder)
    received: list[RawImage] = []
    slow.start(received.append)
    slow.stop()
    assert slow.finished
    assert len(received) <= 1
