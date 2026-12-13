"""The frame buffer: ordering, waiting, taps."""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest
from maple_core.errors import AbortedError
from maple_core.timing import AbortToken, Deadline, FakeClock
from maple_vision.frames import FrameBuffer


def _image(value: int = 0) -> np.ndarray:
    return np.full((4, 6, 3), value, dtype=np.uint8)


def test_nothing_before_the_first_frame():
    buffer = FrameBuffer()
    assert buffer.latest() is None
    assert buffer.wait_newer(0, Deadline.after(0.5, FakeClock())) is None


def test_seq_goes_up_by_one_and_the_capture_time_stays_with_its_image():
    buffer = FrameBuffer()
    first = buffer.publish(_image(1), captured_at=10.0)
    second = buffer.publish(_image(2), captured_at=10.5)

    assert (first.seq, second.seq) == (1, 2)
    assert second.captured_at == 10.5
    assert buffer.latest() is second
    assert second.client_size == (6, 4)
    assert int(second.image[0, 0, 0]) == 2


def test_a_published_frame_cannot_be_drawn_on():
    frame = FrameBuffer().publish(_image(), captured_at=0.0)
    with pytest.raises(ValueError, match="read-only"):
        frame.image[0, 0] = 255
    with pytest.raises(ValueError, match="read-only"):
        frame.image[1:3, 1:3].fill(9)  # a slice shares the protection

    drawable = frame.image.copy()
    drawable[0, 0] = 255


def test_a_frame_already_there_is_returned_at_once_but_not_one_already_seen():
    buffer = FrameBuffer()
    clock = FakeClock()
    frame = buffer.publish(_image(), captured_at=0.0)

    assert buffer.wait_newer(0, Deadline.after(1.0, clock)) is frame
    assert clock.now() == 0.0
    assert buffer.wait_newer(frame.seq, Deadline.after(1.0, clock)) is None
    assert clock.now() == pytest.approx(1.0)


def test_a_waiter_gets_the_frame_published_while_it_waits():
    buffer = FrameBuffer()
    got: list[int] = []
    waiter = threading.Thread(target=lambda: got.append(buffer.wait_newer(0, Deadline.after(5.0)).seq))  # type: ignore[union-attr]
    waiter.start()
    time.sleep(0.05)
    buffer.publish(_image(), captured_at=0.0)
    waiter.join(2.0)

    assert got == [1]


def test_a_waiter_that_is_several_frames_behind_gets_the_newest_only():
    buffer = FrameBuffer()
    for value in range(3):
        buffer.publish(_image(value), captured_at=float(value))
    assert buffer.wait_newer(1, Deadline.after(1.0, FakeClock())).seq == 3  # type: ignore[union-attr]


def test_an_aborted_wait_raises_and_does_not_wait_out_its_deadline():
    buffer = FrameBuffer()
    abort = AbortToken()
    abort.fire("lie detector")
    with pytest.raises(AbortedError, match="lie detector"):
        buffer.wait_newer(0, Deadline.after(60.0), abort)

    late = AbortToken()
    threading.Timer(0.05, late.fire, args=("stop",)).start()
    started = time.perf_counter()
    with pytest.raises(AbortedError):
        buffer.wait_newer(0, Deadline.after(60.0), late)
    assert time.perf_counter() - started < 1.0


def test_a_tap_receives_every_frame_while_it_is_open_and_none_after():
    buffer = FrameBuffer()
    buffer.publish(_image(), captured_at=0.0)  # before the tap: not received
    with buffer.tap() as tap:
        for value in range(3):
            buffer.publish(_image(value), captured_at=float(value))
        assert [frame.seq for frame in tap.drain()] == [2, 3, 4]
        assert tap.drain() == []
        buffer.publish(_image(), captured_at=9.0)
    buffer.publish(_image(), captured_at=10.0)  # after it closed

    assert [frame.seq for frame in tap.drain()] == [5]
    tap.close()  # closing twice is harmless


def test_a_tap_that_falls_behind_drops_the_oldest_and_counts_them():
    buffer = FrameBuffer()
    with buffer.tap(capacity=2) as tap:
        for value in range(5):
            buffer.publish(_image(value), captured_at=float(value))
        assert [frame.seq for frame in tap.drain()] == [4, 5]
        assert tap.dropped == 3


def test_two_taps_each_get_every_frame():
    buffer = FrameBuffer()
    with buffer.tap() as one, buffer.tap() as two:
        buffer.publish(_image(), captured_at=0.0)
        assert len(one.drain()) == len(two.drain()) == 1
