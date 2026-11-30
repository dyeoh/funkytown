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


def _bgra(alpha=255, value=90):
    img = np.full((96, 128, 4), value, np.uint8)
    img[..., 3] = alpha
    return img


def test_torn_kind_flags_unwritten_tiles_only():
    assert capture.torn_kind(_bgra()) is None
    torn = _bgra()
    torn[16:32, 32:64] = 0                      # an all-zero tile (alpha too)
    assert capture.torn_kind(torn) == 'alpha'
    dark = _bgra()
    dark[16:32, 32:64, :3] = 0                  # pure black but opaque: a dark map, kept
    assert capture.torn_kind(dark) == 'black'
    assert capture.torn_kind(_bgra(alpha=0)) is None  # all-zero alpha is the window's convention


def test_torn_images_dropped_until_a_streak_says_alpha_is_unreliable():
    cam = object.__new__(capture._WGCWindowCamera)
    cam.torn, cam._torn_streak, cam._drop_torn = {'alpha': 0, 'black': 0}, 0, True
    torn = _bgra()
    torn[:16, :16] = 0
    assert cam._skip_torn(torn) is True
    assert cam._skip_torn(_bgra()) is False     # a clean image resets the streak
    results = [cam._skip_torn(torn) for _ in range(capture.TORN_MAX_STREAK + 2)]
    assert results[:capture.TORN_MAX_STREAK - 1] == [True] * (capture.TORN_MAX_STREAK - 1)
    assert results[-1] is False                 # gave up dropping
    assert cam.torn['alpha'] == capture.TORN_MAX_STREAK + 3


def test_stats_report_torn_counts_per_window():
    from src.modules.capture_stats import CaptureStats
    now = [0.0]
    lines = []
    stats = CaptureStats(report_every_s=60, clock=lambda: now[0], log=lines.append)
    torn = {'alpha': 5, 'black': 1}
    stats.maybe_report('wgc_window', torn=torn)
    torn['alpha'] = 12
    now[0] = 61.0
    assert stats.maybe_report('wgc_window', torn=torn)
    assert stats.snapshot['torn'] == {'alpha': 7, 'black': 0}
    assert 'torn: 7 dropped / 0 black-block kept' in lines[-1]
