"""WGC window capture: an image the camera has not replaced is not a new frame, and is stamped
with its capture time; get_fresh_player_pos waits for a newer image instead of grabbing one."""

import threading
import time

import numpy as np
from src.modules import capture


class _FakeCamera:
    """latest() like _WGCWindowCamera: (client BGRA image, id, capture time) in one snapshot."""

    def __init__(self):
        self.hwnd = 1
        self.closed = False
        self.image = np.zeros((768, 1366, 4), np.uint8)
        self.frame_id, self.captured_at = 1, 10.0

    def latest(self):
        return self.image, self.frame_id, self.captured_at

    def deliver(self, captured_at):
        self.image = self.image.copy()
        self.frame_id += 1
        self.captured_at = captured_at


def _capture():
    cap = object.__new__(capture.Capture)
    cap.camera = _FakeCamera()
    cap.frame = None
    cap._last_image_id = None
    cap.image_time = None
    return cap


def test_unchanged_image_is_the_same_frame():
    cap = _capture()
    cap.frame = cap.screenshot()
    first = cap.frame
    assert cap.screenshot() is first          # no new WGC image: same object, not a new sample
    assert cap.frame.shape == (768, 1366, 3)  # converted BGRA -> BGR once
    assert cap.image_time == 10.0


def test_new_image_is_a_new_frame_stamped_with_its_capture_time():
    cap = _capture()
    cap.frame = cap.screenshot()
    first = cap.frame
    cap.camera.deliver(captured_at=10.033)
    second = cap.screenshot()
    assert second is not first
    assert cap.image_time == 10.033


def test_no_image_yet_is_none():
    cap = _capture()
    cap.camera.image = None
    assert cap.screenshot() is None


def test_fresh_player_pos_waits_for_a_newer_image_without_grabbing(monkeypatch):
    cap = _capture()
    cap.calibrated = True
    cap.mm_tl, cap.mm_br = (10, 71), (247, 143)
    cap.frame = np.zeros((768, 1366, 3), np.uint8)
    grabs = []
    monkeypatch.setattr(cap, 'screenshot', lambda: grabs.append(1))  # must not be called
    monkeypatch.setattr(capture.utils, 'multi_match', lambda minimap, template, threshold: [(50, 30)])
    monkeypatch.setattr(capture.utils, 'convert_to_relative', lambda point, minimap: (0.2, 0.4))

    def publish_later():
        time.sleep(0.05)
        cap.frame = np.zeros((768, 1366, 3), np.uint8)  # the capture thread's next image

    threading.Thread(target=publish_later).start()
    assert cap.get_fresh_player_pos(timeout_s=1.0) == (0.2, 0.4)
    assert not grabs


def test_fresh_player_pos_gives_up_without_a_newer_image():
    cap = _capture()
    cap.calibrated = True
    cap.mm_tl, cap.mm_br = (10, 71), (247, 143)
    cap.frame = np.zeros((768, 1366, 3), np.uint8)
    assert cap.get_fresh_player_pos(timeout_s=0.05) is None
