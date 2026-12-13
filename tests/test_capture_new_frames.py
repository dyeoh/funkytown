"""The legacy Capture as an adapter over maple_vision's capture service (ADR-0009).

An image the capture has not replaced is not a new frame; a new one is stamped with its
capture time; frames are shared and read-only; get_fresh_player_pos waits for a newer
image; the loop keeps its timers running without images and recalibrates when the
capture session was reopened.
"""

import threading
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from maple_vision.capture.backend import ClientGeometry
from maple_vision.frames import FrameBuffer
from src.common import config
from src.modules import capture

GEOMETRY = ClientGeometry(width=1366, height=768, screen_left=120, screen_top=90, offset_x=1, offset_y=31)
WAIT_S = 3.0


def _service(geometry=GEOMETRY):
    """What the adapter reads from the capture service, set by the test."""
    return SimpleNamespace(geometry=geometry, sessions=1, unwritten_dropped=0)


def _capture():
    cap = object.__new__(capture.Capture)
    cap.frames = FrameBuffer()
    cap.service = _service()
    cap.frame = None
    cap._seq = 0
    cap.image_time = None
    cap.window = {'left': 0, 'top': 0, 'width': 1366, 'height': 768, 'scale_x': 1.0, 'scale_y': 1.0}
    return cap


def _image(value=0):
    return np.full((768, 1366, 3), value, np.uint8)


def _publish(cap, captured_at, value=0):
    return cap.frames.publish(_image(value), captured_at)


def test_unchanged_image_is_the_same_frame():
    cap = _capture()
    cap._take(_publish(cap, 10.0))
    first = cap.frame
    assert cap.screenshot() is first          # no new image: same object, not a new sample
    assert cap.frame.shape == (768, 1366, 3)  # BGR, converted once by the capture service
    assert cap.image_time == 10.0


def test_new_image_is_a_new_frame_stamped_with_its_capture_time():
    cap = _capture()
    cap._take(_publish(cap, 10.0))
    first = cap.frame
    cap._take(_publish(cap, 10.033))
    assert cap.frame is not first
    assert cap.screenshot() is cap.frame
    assert cap.image_time == 10.033


def test_no_image_yet_is_none():
    cap = _capture()
    assert cap.screenshot() is None
    assert cap.screenshot() is None


def test_the_shared_frame_cannot_be_drawn_on_but_a_copy_can():
    cap = _capture()
    cap._take(_publish(cap, 10.0))
    with pytest.raises(ValueError, match='read-only'):
        cap.frame[0, 0] = 255
    with pytest.raises(cv2.error):
        cv2.rectangle(cap.frame, (0, 0), (5, 5), (0, 0, 255), 1)
    crop = cap.frame[10:20, 10:20].copy()   # what every debug picture and overlay does
    cv2.rectangle(crop, (0, 0), (5, 5), (0, 0, 255), 1)


def test_fresh_player_pos_waits_for_a_newer_image(monkeypatch):
    cap = _capture()
    cap.calibrated = True
    cap.mm_tl, cap.mm_br = (10, 71), (247, 143)
    cap._take(_publish(cap, 10.0))
    seen = []
    monkeypatch.setattr(capture, 'find_player',
                        lambda minimap: seen.append(int(minimap[0, 0, 0])) or (50, 30))
    monkeypatch.setattr(capture.utils, 'convert_to_relative', lambda point, minimap: (0.2, 0.4))

    threading.Timer(0.05, lambda: _publish(cap, 10.05, value=7)).start()  # the capture's next image
    assert cap.get_fresh_player_pos(timeout_s=1.0) == (0.2, 0.4)
    assert seen == [7]                        # matched on the newer image, not the current one


def test_fresh_player_pos_gives_up_without_a_newer_image():
    cap = _capture()
    cap.calibrated = True
    cap.mm_tl, cap.mm_br = (10, 71), (247, 143)
    cap._take(_publish(cap, 10.0))
    started = time.perf_counter()
    assert cap.get_fresh_player_pos(timeout_s=0.05) is None
    assert time.perf_counter() - started < 1.0


def test_the_window_is_replaced_as_a_whole_and_a_size_change_is_reported():
    cap = _capture()
    before = cap.window
    assert cap._refresh_window() is False                         # same size: no recalibration
    assert cap.window is not before                               # a new dict: readers keep a consistent one
    assert before == {'left': 0, 'top': 0, 'width': 1366, 'height': 768, 'scale_x': 1.0, 'scale_y': 1.0}
    assert (cap.window['left'], cap.window['top']) == (120, 90)   # the window was dragged

    cap.service.geometry = ClientGeometry(width=1280, height=720, screen_left=-8, screen_top=-4)
    assert cap._refresh_window() is True
    assert cap.window == {'left': 0, 'top': 0, 'width': 1280, 'height': 720,
                          'scale_x': 1280 / 1366, 'scale_y': 720 / 768}

    cap.service.geometry = None                                   # gone or minimised
    kept = cap.window
    assert cap._refresh_window() is None
    assert cap.window is kept


def test_torn_counts_come_from_the_capture_service():
    cap = _capture()
    cap.service.unwritten_dropped = 12
    assert cap.torn_counts() == {'alpha': 12, 'tiles': 0}


class _StopLoop(Exception):
    """Raised inside the capture loop's sleep to end the test's loop thread."""


@pytest.fixture
def loop(monkeypatch):
    """A Capture whose loop runs on a thread, fed by the test; ends cleanly afterwards."""
    monkeypatch.setattr(config, 'state_manager', None, raising=False)   # not in game: provisional calibration
    monkeypatch.setattr(config, 'bot', SimpleNamespace(rune_active=False, rune_pos=(0, 0)), raising=False)
    monkeypatch.setattr(config, 'capture', None, raising=False)
    monkeypatch.setattr(config, 'player_sample', None, raising=False)
    monkeypatch.setattr(capture, 'find_player', lambda minimap: (50.0, 30.0))
    monkeypatch.setattr(capture.utils, 'convert_to_relative', lambda point, minimap: (0.2, 0.4))
    monkeypatch.setattr(capture, 'WINDOW_WAIT_S', 0.05)
    stop = threading.Event()
    real_sleep = time.sleep

    def sleep(seconds):
        if stop.is_set():
            raise _StopLoop
        real_sleep(min(seconds, 0.02))

    monkeypatch.setattr(capture, 'time', SimpleNamespace(sleep=sleep, perf_counter=time.perf_counter))
    cap = capture.Capture()
    cap.service = _service()

    def run():
        try:
            cap._main()
        except _StopLoop:
            pass

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    yield cap
    stop.set()
    cap.service.geometry = None      # sends the loop to its window wait, where the sleep ends it
    thread.join(WAIT_S)
    assert not thread.is_alive()


def _game_frame():
    """A 1366x768 frame with the docked minimap of the Laboratory in its top-left corner."""
    corner = cv2.imread(str(Path(__file__).parent / 'fixtures' / 'minimap' / 'clear.jpg'))
    frame = np.zeros((768, 1366, 3), np.uint8)
    frame[:corner.shape[0], :corner.shape[1]] = corner
    return frame


def _until(condition, what):
    deadline = time.perf_counter() + WAIT_S
    while not condition():
        assert time.perf_counter() < deadline, what
        time.sleep(0.01)


def test_the_loop_follows_new_images_and_makes_no_sample_without_one(loop):
    first = loop.frames.publish(_game_frame(), 10.0)
    _until(lambda: loop.calibrated, 'calibrated on the first image')
    assert loop.frame is first.image
    assert (loop.window['width'], loop.window['left']) == (1366, 120)

    second = loop.frames.publish(_game_frame(), 12.5)
    _until(lambda: config.player_sample is not None and config.player_sample[3] == 12.5,
           'a sample for the new image')
    assert loop.frame is second.image
    assert loop.image_time == 12.5
    x, y, seq, grabbed_at, width = config.player_sample
    assert (x, y, grabbed_at) == (50.0, 30.0, 12.5)

    ticks = loop.stats._ticks
    _until(lambda: loop.stats._ticks >= ticks + 3, 'the loop keeps turning without images')
    assert config.player_sample[2] == seq           # no new image: no new sample
    assert loop.frame is second.image


def test_a_reopened_capture_session_is_recalibrated_on_one_of_its_own_images(loop):
    loop.frames.publish(_game_frame(), 10.0)
    _until(lambda: loop.calibrated, 'calibrated')

    loop.service.sessions = 2                        # the client was restarted: a new capture session
    _until(lambda: not loop.calibrated, 'the old calibration is dropped')
    time.sleep(0.2)
    assert not loop.calibrated                       # the old session's last image is not used again

    third = loop.frames.publish(_game_frame(), 20.0)
    _until(lambda: loop.calibrated, 'calibrated on the new session')
    assert loop.frame is third.image
    assert loop._session == 2


def test_a_window_that_went_away_or_changed_size_drops_the_calibration(loop):
    loop.frames.publish(_game_frame(), 10.0)
    _until(lambda: loop.calibrated, 'calibrated')

    loop.service.geometry = None                     # minimised or closed
    _until(lambda: not loop.calibrated, 'not calibrated without a window')

    loop.service.geometry = GEOMETRY                 # it is back; the buffer still holds the image from before
    time.sleep(0.3)
    assert not loop.calibrated                       # that image is not used to calibrate

    fresh = loop.frames.publish(_game_frame(), 30.0)
    _until(lambda: loop.calibrated, 'calibrated on an image from after it came back')
    assert loop.frame is fresh.image


def test_a_window_that_changed_size_is_recalibrated_on_a_newer_image(loop):
    loop.frames.publish(_game_frame(), 10.0)
    _until(lambda: loop.calibrated, 'calibrated')

    loop.service.geometry = ClientGeometry(width=1280, height=720, screen_left=0, screen_top=0)
    _until(lambda: not loop.calibrated, 'the old corners are dropped')
    time.sleep(0.3)
    assert not loop.calibrated                       # not on the image of the old size

    loop.frames.publish(_game_frame(), 31.0)
    _until(lambda: loop.calibrated and loop.window['width'] == 1280,
           'calibrated again at the new size')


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
