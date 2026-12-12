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
    monkeypatch.setattr(capture, 'find_player', lambda minimap: (50, 30))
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


def test_zero_alpha_in_part_of_the_image_is_unwritten():
    assert not capture.has_unwritten_pixels(_bgra())
    torn = _bgra()
    torn[16:32, 32:64] = 0                          # an all-zero tile (alpha too)
    assert capture.has_unwritten_pixels(torn)
    assert not capture.has_unwritten_pixels(_bgra(alpha=0))  # all-zero alpha is the window's convention


def test_tiles_sit_on_the_window_image_grid():
    img = _bgra()
    img[8:16, 16:32, :3] = 0                        # tile (1, 1) of a client at the window's origin
    assert capture.tile_centres(img, 0, 0)[1, 1] == 0
    shifted = capture.tile_centres(img[3:, 5:], 5, 3)   # same image, client at (5, 3) in the window
    assert shifted[0, 0] == 0                           # the grid still starts at the window's (16, 8)


def _torn(img, previous_img, x=0, y=0):
    return capture.torn_tiles(img, x, y, capture.tile_centres(img, x, y), capture.tile_centres(previous_img, x, y))


def test_a_tile_gone_black_is_torn_but_a_dark_area_or_a_fade_is_not():
    torn = _bgra()
    torn[8:16, 16:32, :3] = 0
    assert _torn(torn, _bgra()) == 1
    assert _torn(torn, torn) == 0                   # black in both: a dark area
    assert _torn(_bgra(value=0), _bgra()) == 0      # the whole image at once: a fade
    centre_only = _bgra()
    centre_only[12, 24, :3] = 0                     # a black pixel at the centre is not a black tile
    assert _torn(centre_only, _bgra()) == 0
    assert capture.torn_tiles(torn, 0, 0, capture.tile_centres(torn, 0, 0), None) == 0  # no history yet


def test_torn_images_dropped_but_never_more_than_a_streak(monkeypatch):
    monkeypatch.setattr(capture, 'DROP_BLACK_TILES', True)
    cam = object.__new__(capture._WGCWindowCamera)
    cam.torn, cam._torn_streak, cam._tiles = {'alpha': 0, 'tiles': 0}, 0, None
    cam._last_client, cam._last_torn_sample = None, {}
    assert cam._skip_torn(_bgra(), 0, 0) is False   # clean: accepted, becomes the reference
    torn = _bgra()
    torn[8:16, 16:32, :3] = 0
    results = [cam._skip_torn(torn, 0, 0) for _ in range(capture.TORN_MAX_STREAK + 1)]
    assert results == [True] * capture.TORN_MAX_STREAK + [False]   # one let through after the streak
    assert cam.torn['tiles'] == capture.TORN_MAX_STREAK
    assert cam._skip_torn(torn, 0, 0) is False      # the let-through image is now the reference


def test_stats_report_torn_counts_per_window():
    from src.modules.capture_stats import CaptureStats
    now = [0.0]
    lines = []
    stats = CaptureStats(report_every_s=60, clock=lambda: now[0], log=lines.append)
    torn = {'alpha': 5, 'tiles': 1}
    stats.maybe_report('wgc_window', torn=torn)
    torn['alpha'] = 12
    now[0] = 61.0
    assert stats.maybe_report('wgc_window', torn=torn)
    assert stats.snapshot['torn'] == {'alpha': 7, 'tiles': 0}
    assert 'torn: 7 zero-alpha dropped / 0 black-tile seen' in lines[-1]


def test_black_tiles_only_counted_while_the_rule_is_off(monkeypatch):
    monkeypatch.setattr(capture, 'DROP_BLACK_TILES', False)
    cam = object.__new__(capture._WGCWindowCamera)
    cam.torn, cam._torn_streak, cam._tiles = {'alpha': 0, 'tiles': 0}, 0, None
    cam._last_client, cam._last_torn_sample = None, {}
    saved = []
    monkeypatch.setattr(cam, '_sample_torn', lambda client, category='torn': saved.append(category))
    assert cam._skip_torn(_bgra(), 0, 0) is False
    torn = _bgra()
    torn[8:16, 16:32, :3] = 0
    assert cam._skip_torn(torn, 0, 0) is False
    assert cam.torn == {'alpha': 0, 'tiles': 1} and saved == ['torn']


def _minimap_with_marker(at=(60, 30), neighbour=None):
    import cv2
    mm = np.full((71, 182, 3), 40, np.uint8)
    sprite = capture.PLAYER_SPRITE
    h, w = sprite.shape[:2]
    if neighbour is not None:                       # something drawn next to the dot (a summon diamond)
        nx, ny = neighbour
        cv2.fillConvexPoly(mm, np.array([[nx, ny - 6], [nx + 6, ny], [nx, ny + 6], [nx - 6, ny]]), (60, 60, 230))
    x, y = at
    alpha = sprite[..., 3:4].astype(np.float32) / 255
    mm[y:y + h, x:x + w] = (sprite[..., :3] * alpha + mm[y:y + h, x:x + w] * (1 - alpha)).astype(np.uint8)
    return mm


def test_player_marker_found_by_the_games_sprite_even_next_to_a_summon():
    for neighbour in (None, (73, 35)):
        pos = capture.find_player(_minimap_with_marker((60, 30), neighbour))
        assert pos is not None and abs(pos[0] - 65) < 0.5 and abs(pos[1] - 35) < 0.5


def test_no_player_marker_no_position():
    assert capture.find_player(np.full((71, 182, 3), 40, np.uint8)) is None
