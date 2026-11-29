"""WGC: an image the camera has not replaced is not a new frame (no fresh timestamp either)."""

import numpy as np
from src.modules import capture


class _FakeWGC:
    def __init__(self):
        self.image = np.zeros((768, 1366, 4), np.uint8)
        self.frame_id, self.arrived_at = 1, 10.0

    def frame_info(self):
        return self.frame_id, self.arrived_at

    def grab(self, region=None):
        left, top, right, bottom = region
        return self.image[top:bottom, left:right]

    def deliver(self, arrived_at):
        self.image = self.image.copy()
        self.frame_id += 1
        self.arrived_at = arrived_at


def _capture(monkeypatch):
    monkeypatch.setattr(capture, '_CAPTURE_BACKEND', 'wgc')
    cap = object.__new__(capture.Capture)
    cap.window = {'left': 0, 'top': 0, 'width': 1366, 'height': 768}
    cap.camera = _FakeWGC()
    cap.frame = None
    cap._last_image_id = None
    cap.image_time = None
    cap._screenshot_failures = 0
    return cap


def test_unchanged_image_is_the_same_frame(monkeypatch):
    cap = _capture(monkeypatch)
    cap.frame = cap.screenshot()
    first = cap.frame
    assert cap.screenshot() is first          # no new WGC image: same object, not a new sample
    assert cap.frame.shape == (768, 1366, 3)  # still converted BGRA -> BGR


def test_new_image_is_a_new_frame_stamped_with_its_arrival(monkeypatch):
    cap = _capture(monkeypatch)
    cap.frame = cap.screenshot()
    first = cap.frame
    cap.camera.deliver(arrived_at=10.06)
    second = cap.screenshot()
    assert second is not first
    assert cap.image_time == 10.06
