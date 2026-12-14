"""The legacy Capture as an adapter over maple_vision's capture service and minimap tracker (ADR-0009).

The service and the tracker are the real ones, fed by a fake backend one image at a
time; the adapter's loop is run one turn at a time. What is checked here is only what
the adapter adds: the names the legacy bot reads are filled from the tracker's outputs,
``calibrated = False`` asks for a new calibration, and the map comes from the routine.
The rules themselves are tested in packages/vision and tests/parity.
"""

import threading
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from maple_vision.capture.backend import ClientGeometry, FakeBackend
from maple_vision.capture.stats import CaptureSnapshot
from maple_vision.minimap.calibration import GamePhase, Source
from maple_vision.minimap.tracker import MinimapSnapshot, TrackContext
from src.common import config
from src.common.bot_state import BotState
from src.modules import capture

GEOMETRY = ClientGeometry(width=1366, height=768, screen_left=120, screen_top=90, offset_x=0, offset_y=0)
LABORATORY = ((10, 71), (247, 143))   # the minimap picture on clear.jpg
MARKER_AT = (100, 100)                # where _game_frame draws the player's marker (screen pixels)


class _Rig:
    """A Capture whose service is fed by the test."""

    def __init__(self):
        self.backend = FakeBackend(GEOMETRY)
        self.cap = capture.Capture()
        self.cap.service.step()          # opens the backend

    def feed(self, image, captured_at):
        """One image from the game: through the service and the tracker, then one turn of the adapter."""
        self.backend.emit(cv2.cvtColor(image, cv2.COLOR_BGR2BGRA), captured_at)
        self.cap.service.step()
        self.cap._turn()
        return self.cap.frames.latest()

    def idle(self):
        """A turn of the service without an image, then one of the adapter."""
        self.cap.service.step()
        self.cap._turn()


@pytest.fixture
def rig(monkeypatch, tmp_path):
    monkeypatch.setattr(config, 'state_manager', None, raising=False)   # not in game: provisional calibration
    monkeypatch.setattr(config, 'bot', SimpleNamespace(rune_active=False, rune_pos=(0, 0)), raising=False)
    monkeypatch.setattr(config, 'routine', None, raising=False)
    monkeypatch.setattr(config, 'capture', None, raising=False)
    monkeypatch.setattr(config, 'player_sample', None, raising=False)
    monkeypatch.setattr(config, 'player_pos', (0, 0), raising=False)
    monkeypatch.setattr(capture, 'MAPS_FOLDER', tmp_path / 'maps')
    monkeypatch.setattr(capture, 'OUTPUT_WAIT_S', 0.02)
    rig = _Rig.__new__(_Rig)
    monkeypatch.setattr(capture.Capture, '_open_backend', lambda self: rig.backend)
    rig.__init__()
    yield rig
    rig.cap.service.stop()


def _game_frame(marker=MARKER_AT):
    """A 1366x768 frame with the docked minimap of the Laboratory, and the player's marker on it."""
    corner = cv2.imread(str(Path(__file__).parent / 'fixtures' / 'minimap' / 'clear.jpg'))
    frame = np.zeros((768, 1366, 3), np.uint8)
    frame[:corner.shape[0], :corner.shape[1]] = corner
    (left, top), (right, bottom) = LABORATORY
    frame[top:bottom, left:right] = 30           # an empty minimap picture: no marker of the recording
    if marker is not None:
        sprite = cv2.imread(str(capture.PLAYER_SPRITE_PATH), cv2.IMREAD_UNCHANGED)
        patch = frame[marker[1]:marker[1] + sprite.shape[0], marker[0]:marker[0] + sprite.shape[1]]
        patch[sprite[..., 3] > 0] = sprite[..., :3][sprite[..., 3] > 0]
    return frame


def _in_state(monkeypatch, state):
    monkeypatch.setattr(config, 'state_manager', SimpleNamespace(state=state), raising=False)


# --- frames -------------------------------------------------------------------------------


def test_no_image_yet_is_none(rig):
    assert rig.cap.screenshot() is None
    assert rig.cap.frame is None
    assert not rig.cap.calibrated


def test_a_new_image_is_a_new_frame_stamped_with_its_capture_time(rig):
    first = rig.feed(_game_frame(), 10.0)
    assert rig.cap.frame is first.image
    assert rig.cap.screenshot() is first.image     # no new image: the same object, not a new sample
    assert rig.cap.frame.shape == (768, 1366, 3)   # BGR, converted once by the capture service
    assert rig.cap.image_time == 10.0

    second = rig.feed(_game_frame(), 10.033)
    assert rig.cap.frame is second.image
    assert rig.cap.frame is not first.image
    assert rig.cap.image_time == 10.033


def test_the_shared_frame_cannot_be_drawn_on_but_a_copy_can(rig):
    rig.feed(_game_frame(), 10.0)
    with pytest.raises(ValueError, match='read-only'):
        rig.cap.frame[0, 0] = 255
    with pytest.raises(cv2.error):
        cv2.rectangle(rig.cap.frame, (0, 0), (5, 5), (0, 0, 255), 1)
    crop = rig.cap.frame[10:20, 10:20].copy()   # what every debug picture and overlay does
    cv2.rectangle(crop, (0, 0), (5, 5), (0, 0, 255), 1)


# --- the minimap and the player ---------------------------------------------------------------


def test_a_calibrated_frame_fills_what_the_legacy_bot_reads(rig):
    frame = rig.feed(_game_frame(), 10.0)
    cap = rig.cap
    assert cap.calibrated
    assert cap.ready
    assert (cap.mm_tl, cap.mm_br) == LABORATORY
    assert cap.minimap_ratio == (247 - 10) / (143 - 71)
    assert cap.minimap_sample.shape == (72, 237, 3)
    assert np.shares_memory(cap.minimap_sample, frame.image)
    assert cap.minimap['minimap'].shape == (72, 237, 3)
    assert cap.minimap['rune_active'] is False
    assert cap.minimap['player_pos'] == config.player_pos


def test_the_players_position_is_published_as_before(rig):
    rig.feed(_game_frame(), 12.5)
    x, y, seq, grabbed_at, width = config.player_sample
    assert x == pytest.approx(MARKER_AT[0] + 5 - LABORATORY[0][0], abs=0.6)   # the marker's centre in the picture
    assert y == pytest.approx(MARKER_AT[1] + 5 - LABORATORY[0][1], abs=0.6)
    assert (seq, grabbed_at, width) == (1, 12.5, 237)
    # utils.convert_to_relative: x over the width, y over the ratio and the height
    assert config.player_pos == (x / 237, y / rig.cap.minimap_ratio / 72)


def test_a_frame_without_the_marker_keeps_the_last_position_and_makes_no_sample(rig):
    rig.feed(_game_frame(), 10.0)
    position, sample = config.player_pos, config.player_sample
    rig.feed(_game_frame(marker=None), 10.033)
    assert config.player_pos == position
    assert config.player_sample == sample
    assert rig.cap.image_time == 10.033            # the frame itself is the new one
    rig.feed(_game_frame(marker=(120, 100)), 10.066)
    assert config.player_sample[2] == sample[2] + 1
    assert config.player_sample[0] == pytest.approx(sample[0] + 20, abs=0.6)


def test_a_turn_without_an_image_changes_nothing_but_the_window(rig):
    frame = rig.feed(_game_frame(), 10.0)
    sample = config.player_sample
    rig.backend.geometry = ClientGeometry(width=1366, height=768, screen_left=300, screen_top=200)
    rig.idle()
    rig.idle()
    assert config.player_sample == sample
    assert rig.cap.frame is frame.image
    assert rig.cap.calibrated
    assert (rig.cap.window['left'], rig.cap.window['top']) == (300, 200)   # the window was dragged


# --- asking for a calibration -------------------------------------------------------------


def test_calibrated_false_asks_for_a_new_calibration_and_reads_true_once_it_is_made(rig):
    rig.feed(_game_frame(), 10.0)
    first = rig.cap._calibration
    rig.cap.calibrated = False                     # what listener.recalibrate_minimap does
    assert not rig.cap.calibrated
    rig.idle()
    assert not rig.cap.calibrated                  # not on the calibration from before the request
    rig.feed(_game_frame(), 10.1)
    assert rig.cap.calibrated
    assert rig.cap._calibration is not first
    assert rig.cap._calibration.generation == 1


def test_calibrated_true_cannot_be_set_from_outside(rig):
    rig.cap.calibrated = True
    assert not rig.cap.calibrated


def test_force_recalibrate_makes_the_next_request_measure_the_screen(rig, monkeypatch, tmp_path):
    _in_state(monkeypatch, BotState.IDLE)                                    # in game, not farming
    monkeypatch.setattr(config, 'routine', SimpleNamespace(path='lockeddoorvac.csv'), raising=False)
    rig.cap.calibrator._store.save('lockeddoor', capture_box(LABORATORY), (1366, 768))
    rig.feed(_game_frame(), 10.0)
    assert rig.cap._calibration.source is Source.CACHED

    rig.cap.calibrated = False                     # a plain request reads the cache again
    rig.feed(_game_frame(), 10.1)
    assert rig.cap._calibration.source is Source.CACHED

    rig.cap.force_recalibrate = True               # what Bot._reload_content does, in this order
    rig.cap.calibrated = False
    assert rig.cap.force_recalibrate is False      # used up by the request
    rig.feed(_game_frame(), 10.2)
    assert rig.cap.calibrated
    assert rig.cap._calibration.source is Source.MEASURED


def capture_box(corners):
    from maple_vision.minimap.box import Box
    return Box.from_corners(*corners)


def test_a_window_that_went_away_drops_the_calibration_until_its_next_image(rig):
    rig.feed(_game_frame(), 10.0)
    rig.backend.geometry = None                    # minimised
    kept = rig.cap.window
    time.sleep(0.11)                               # the service looks at the backend every 0.1 s
    rig.idle()
    rig.idle()
    assert not rig.cap.calibrated
    assert rig.cap.window is kept                  # the last window is kept
    rig.backend.geometry = GEOMETRY
    time.sleep(0.11)
    rig.idle()
    assert not rig.cap.calibrated                  # back, but no image of it yet
    fresh = rig.feed(_game_frame(), 30.0)
    assert rig.cap.calibrated
    assert rig.cap.frame is fresh.image


def test_a_reopened_capture_session_is_recalibrated_on_one_of_its_own_images(rig):
    rig.feed(_game_frame(), 10.0)
    first = rig.cap._calibration
    rig.backend.closed = True                      # the client was restarted
    time.sleep(0.11)
    rig.idle()
    rig.backend = FakeBackend(GEOMETRY)
    rig.idle()                                     # the service opens the new window: a new session
    assert rig.cap.service.sessions == 2
    assert rig.cap._calibration is first           # nothing new until the new session delivers
    fresh = rig.feed(_game_frame(), 20.0)
    assert rig.cap._calibration is not first
    assert rig.cap._calibration.session == 2
    assert rig.cap._calibration.frame_seq == fresh.seq
    assert rig.cap.calibrated


# --- the map and the phase ----------------------------------------------------------------


@pytest.mark.parametrize(('routine', 'expected'), [
    ('royallib2loot.csv', 'royallib2'),
    ('royallib2vac.csv', 'royallib2'),
    ('wavesofthevoid1.csv', 'wavesofthevoid1'),
    (str(Path('resources', 'routines', 'shadower', 'lockeddoorvac.csv')), 'lockeddoor'),
    ('lootvac.csv', None),
    ('', None),
    (None, None),
])
def test_the_map_of_a_routine(routine, expected):
    assert capture.map_name(routine) == expected


def test_the_tracker_is_told_the_phase_and_the_loaded_routines_map(rig, monkeypatch):
    monkeypatch.setattr(config, 'routine', SimpleNamespace(path='sunkenruins3loot.csv'), raising=False)
    assert rig.cap._track_context() == TrackContext(GamePhase.PRE_GAME, 'sunkenruins3')
    _in_state(monkeypatch, BotState.IDLE)
    assert rig.cap._track_context() == TrackContext(GamePhase.IN_GAME, 'sunkenruins3')
    _in_state(monkeypatch, BotState.ENABLED)
    assert rig.cap._track_context() == TrackContext(GamePhase.FARMING, 'sunkenruins3')
    assert capture.Capture.get_map_name() == 'sunkenruins3'
    assert capture.Capture.get_map_name('lockeddoorvac.csv') == 'lockeddoor'


def test_a_routine_about_to_be_loaded_names_the_map_until_it_is(rig, monkeypatch):
    # Maple2 2026-12-13: after a character swap the old map's cached box was read for the new map.
    monkeypatch.setattr(config, 'routine', SimpleNamespace(path='sunkenruins3loot.csv'), raising=False)
    _in_state(monkeypatch, BotState.ENABLED)
    rig.cap.pending_routine = 'lockeddoorvac.csv'
    assert rig.cap._track_context().map_key == 'lockeddoor'
    rig.cap.pending_routine = None                 # the routine has been loaded
    assert rig.cap._track_context().map_key == 'sunkenruins3'


def test_with_no_routine_no_map_is_named(rig):
    assert rig.cap._track_context() == TrackContext(GamePhase.PRE_GAME, None)


# --- a fresh position ---------------------------------------------------------------------


def test_fresh_player_pos_waits_for_a_newer_image(rig):
    rig.feed(_game_frame(), 10.0)
    old = config.player_pos

    def next_image():
        rig.backend.emit(cv2.cvtColor(_game_frame(marker=(140, 110)), cv2.COLOR_BGR2BGRA), 10.05)
        rig.cap.service.step()

    threading.Timer(0.05, next_image).start()      # the capture's next image
    fresh = rig.cap.get_fresh_player_pos(timeout_s=2.0)
    assert fresh is not None
    assert fresh[0] == pytest.approx(old[0] + 40 / 237, abs=0.005)   # on the newer image, not the current one
    assert config.player_pos == old                # the adapter's own loop has not run


def test_fresh_player_pos_gives_up_without_a_newer_image(rig):
    rig.feed(_game_frame(), 10.0)
    started = time.perf_counter()
    assert rig.cap.get_fresh_player_pos(timeout_s=0.05) is None
    assert time.perf_counter() - started < 1.0


def test_fresh_player_pos_is_none_without_a_calibration_or_without_the_marker(rig):
    assert rig.cap.get_fresh_player_pos(timeout_s=0.05) is None      # nothing calibrated yet
    rig.feed(_game_frame(), 10.0)

    def next_image():
        rig.backend.emit(cv2.cvtColor(_game_frame(marker=None), cv2.COLOR_BGR2BGRA), 10.05)
        rig.cap.service.step()

    threading.Timer(0.05, next_image).start()
    assert rig.cap.get_fresh_player_pos(timeout_s=2.0) is None       # a newer image, but no marker on it


# --- the window, the report, the sprite ---------------------------------------------------


def test_the_window_is_replaced_as_a_whole(rig):
    cap = rig.cap
    before = cap.window
    assert before == {'left': 0, 'top': 0, 'width': 1366, 'height': 768, 'scale_x': 1.0, 'scale_y': 1.0}
    assert cap._refresh_window() is True
    assert cap.window is not before                               # a new dict: readers keep a consistent one
    assert (cap.window['left'], cap.window['top']) == (120, 90)

    cap.service._geometry = ClientGeometry(width=1280, height=720, screen_left=-8, screen_top=-4)
    assert cap._refresh_window() is True
    assert cap.window == {'left': 0, 'top': 0, 'width': 1280, 'height': 720,
                          'scale_x': 1280 / 1366, 'scale_y': 720 / 768}

    cap.service._geometry = None                                  # gone or minimised
    kept = cap.window
    assert cap._refresh_window() is False
    assert cap.window is kept


def test_torn_counts_come_from_the_capture_service(rig):
    for _ in range(3):
        unwritten = np.full((768, 1366, 4), 200, np.uint8)
        unwritten[:8, :16] = 0
        rig.backend.emit(unwritten, 10.0)
    assert rig.cap.torn_counts() == {'alpha': 3, 'tiles': 0}


def test_the_status_report_keeps_its_shape():
    service = SimpleNamespace(snapshot=None)
    tracker = SimpleNamespace(snapshot=None)
    report = capture.CaptureReport(service, tracker)
    assert report.snapshot == {}                                   # before the first minute is over
    service.snapshot = CaptureSnapshot('wgc', 60.0, 28.6, 0.8, 3.4, 0.86, unwritten=118, overrun=0)
    assert report.snapshot['samples_per_s'] == 0.0                 # the tracker's minute is not over yet
    tracker.snapshot = MinimapSnapshot(60.0, 28.6, 28.5, missed=6, lost=0, calibrations=0)
    assert report.snapshot == {
        'backend': 'wgc_window', 'window_s': 60.0, 'images_per_s': 28.6, 'samples_per_s': 28.5,
        'age_ms_p50': 0.8, 'age_ms_p95': 3.4, 'torn': {'alpha': 118, 'tiles': 0},
    }


def test_a_missing_marker_sprite_stops_the_bot_at_start_with_a_clear_message(monkeypatch, tmp_path):
    monkeypatch.setattr(config, 'capture', None, raising=False)
    monkeypatch.setattr(capture, 'PLAYER_SPRITE_PATH', tmp_path / 'nowhere.png')
    with pytest.raises(FileNotFoundError, match='minimap marker'):
        capture.Capture()
