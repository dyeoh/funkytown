"""The minimap is never cached from a login screen; old caches from before that are dropped."""

import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from src.common import config
from src.common.bot_state import BotState
from src.modules import capture, map_cache


@pytest.mark.parametrize('state', sorted(capture.PRE_GAME_STATES, key=lambda s: s.value))
def test_login_screens_are_not_in_game(state_manager, state):
    state_manager.set_state(state)
    assert not capture.in_game()


@pytest.mark.parametrize('state', [BotState.IDLE, BotState.ENABLED, BotState.REVIVING, BotState.CHANGING_CHANNELS])
def test_game_states_are_in_game(state_manager, state):
    state_manager.set_state(state)
    assert capture.in_game()


def test_no_state_manager_is_not_in_game(monkeypatch):
    monkeypatch.setattr(config, 'state_manager', None)
    assert not capture.in_game()


def test_cache_from_the_previous_detector_is_ignored(tmp_path, monkeypatch):
    maps = tmp_path / 'resources' / 'maps'
    maps.mkdir(parents=True)
    (maps / 'pathtocastlegate3.json').write_text(json.dumps({
        'detector_version': 3, 'mm_tl': [3, 3], 'mm_br': [338, 189],
        'window_width': 1366, 'window_height': 768,
    }))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(map_cache.MapCache, 'get_map_name', staticmethod(lambda routine_path=None: 'pathtocastlegate3'))
    assert map_cache.MapCache().load({'width': 1366, 'height': 768}) is None


@pytest.mark.parametrize(('tl', 'br', 'ok'), [
    ((10, 71), (247, 143), True),     # Laboratory minimap
    ((10, 71), (176, 145), True),     # royallib2, the smallest cached
    ((10, 32), (40, 62), False),      # the 30x30 box Maple2 cached after login
    ((3, 3), (338, 50), False),       # too short
    ((10, 71), (378, 147), True),     # Henesys, wider than a quarter of the screen
    ((3, 3), (338, 189), False),      # the login panel
    ((0, 0), (683, 256), False),      # a window covering the corner
    ((481, 123), (605, 250), False),  # scenery Maple cached mid-screen (2026-11-30)
])
def test_plausible_minimap(tl, br, ok):
    assert capture.plausible_minimap(tl, br) is ok


@pytest.mark.parametrize(('state', 'expected'), [
    (BotState.ENABLED, True), (BotState.IDLE, False), (BotState.IN_CASH_SHOP, False), (BotState.LOGIN, False),
])
def test_only_farming_may_cache_the_routines_minimap(state_manager, state, expected):
    state_manager.set_state(state)
    assert capture.farming() is expected


def test_same_box_tolerance():
    assert capture.same_box(((10, 71), (247, 143)), ((11, 72), (249, 141)))
    assert not capture.same_box(((10, 71), (247, 143)), ((10, 71), (247, 150)))
    assert not capture.same_box(None, ((10, 71), (247, 143)))


def _frame_with_boxes(real_closed):
    """Top-left of a client: the 30x30 map emblem, scenery, and the minimap (border open if covered)."""
    import cv2
    import numpy as np
    frame = np.full((256, 683, 3), 40, np.uint8)
    cv2.rectangle(frame, (7, 24), (37, 54), (230, 230, 230), 2)       # map emblem
    cv2.rectangle(frame, (478, 120), (608, 253), (230, 230, 230), 2)  # scenery
    cv2.rectangle(frame, (7, 68), (250, 146), (230, 230, 230), 2)     # minimap
    if not real_closed:
        frame[100:120, 5:12] = 40  # its left border covered for a frame
    return frame


def test_in_game_detection_takes_only_the_docked_minimap():
    found = capture._detect_minimap_bounds(_frame_with_boxes(True), accept=capture.plausible_minimap)
    assert found == ((6, 67), (252, 148))  # outer edge of the 2 px border
    assert capture._detect_minimap_bounds(_frame_with_boxes(False), accept=capture.plausible_minimap) is None
    # without the filter (before login) the largest closed box wins, as before
    assert capture._detect_minimap_bounds(_frame_with_boxes(False))[0] == (477, 119)


# --- Maple2 2026-12-13: after a character swap the bot farmed on the previous map's cached box ---
# The swap's recalibration read the cache under the routine that was still loaded; the fresh
# measurement that should have replaced it found no border, because the parked mouse cursor lay
# on the border's top line and its dark outline cut the ring open.

MINIMAP_FIX = Path(__file__).parent / 'fixtures' / 'minimap'
LABORATORY_BORDER = ((7, 68), (250, 146))        # the outer edge of that map's minimap border
LABORATORY, SUNKEN_RUINS = ((10, 71), (247, 143)), ((10, 71), (192, 142))
WINDOW = {'width': 1366, 'height': 768}


def _top_left(name):
    """The top-left of a real client frame: what the minimap is searched in."""
    area = cv2.imread(str(MINIMAP_FIX / name))
    assert area is not None, name
    return area


def _screen(name):
    """A whole client frame with that top-left."""
    frame = np.full((768, 1366, 3), 40, np.uint8)
    area = _top_left(name)
    frame[:area.shape[0], :area.shape[1]] = area
    return frame


def test_the_border_is_found_with_the_mouse_cursor_on_its_top_line():
    clear = capture._detect_minimap_bounds(_top_left('clear.jpg'), accept=capture.plausible_minimap)
    under_cursor = _top_left('cursor_on_border.jpg')
    covered = capture._detect_minimap_bounds(under_cursor, accept=capture.plausible_minimap)
    assert clear == covered == LABORATORY_BORDER


def test_the_sides_give_the_same_box_as_the_closed_ring():
    gray = cv2.cvtColor(_top_left('clear.jpg'), cv2.COLOR_BGR2GRAY)
    bright = cv2.inRange(gray, capture._MINIMAP_BORDER_BRIGHTNESS_MIN, 255) > 0
    assert capture._bounds_by_sides(bright, capture.plausible_minimap) == LABORATORY_BORDER


def _drawn_border(cut=None):
    frame = np.full((256, 683, 3), 40, np.uint8)
    cv2.rectangle(frame, (7, 68), (250, 146), (230, 230, 230), 2)
    if cut is not None:
        frame[60:75, cut[0]:cut[1]] = 40           # something dark over the top line
    return frame


def test_a_top_line_cut_in_two_is_still_a_border_but_one_mostly_gone_is_not():
    whole = capture._detect_minimap_bounds(_drawn_border(), accept=capture.plausible_minimap)
    plausible = capture.plausible_minimap
    assert capture._detect_minimap_bounds(_drawn_border(cut=(50, 75)), accept=plausible) == whole
    assert capture._detect_minimap_bounds(_drawn_border(cut=(40, 230)), accept=plausible) is None


def test_the_cursor_over_the_top_left_corner_does_not_hide_the_border():
    frame = _drawn_border()
    whole = capture._detect_minimap_bounds(frame, accept=capture.plausible_minimap)
    frame[60:84, 0:22] = 40                        # the corner and the top of the left side are covered
    assert capture._detect_minimap_bounds(frame, accept=capture.plausible_minimap) == whole


def test_a_bright_row_just_above_the_border_is_not_taken_for_its_top_line():
    frame = _drawn_border(cut=(50, 75))
    whole = capture._detect_minimap_bounds(_drawn_border(), accept=capture.plausible_minimap)
    frame[63, 5:253] = 230                         # a line of some header 4 px above the border
    assert capture._detect_minimap_bounds(frame, accept=capture.plausible_minimap) == whole


def test_a_bigger_bright_box_elsewhere_is_not_the_docked_minimap():
    frame = _drawn_border(cut=(50, 75))
    whole = capture._detect_minimap_bounds(_drawn_border(), accept=capture.plausible_minimap)
    cv2.rectangle(frame, (300, 60), (660, 240), (230, 230, 230), 2)     # a window further right
    frame[55:70, 400:430] = 40                                          # ... its top line cut as well
    bright = cv2.inRange(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 190, 255) > 0
    assert capture._bounds_by_sides(bright) == whole                    # even without the plausibility filter


def test_a_cached_box_is_dropped_when_the_screen_shows_another_minimap(capsys):
    cap = capture.Capture.__new__(capture.Capture)
    for name in ('clear.jpg', 'cursor_on_border.jpg'):
        assert cap._cache_on_screen(SUNKEN_RUINS, _screen(name)) is None       # the previous map's box
        assert 'is not the one on screen' in capsys.readouterr().out
        assert cap._cache_on_screen(LABORATORY, _screen(name)) == LABORATORY   # this map's: kept
    assert capsys.readouterr().out == ''


def test_a_cached_box_is_kept_when_nothing_can_be_measured():
    cap = capture.Capture.__new__(capture.Capture)
    covered = np.full((768, 1366, 3), 40, np.uint8)                 # a window over the corner
    assert cap._cache_on_screen(SUNKEN_RUINS, covered) == SUNKEN_RUINS
    assert cap._cache_on_screen(SUNKEN_RUINS, None) == SUNKEN_RUINS    # no frame yet
    assert cap._cache_on_screen(None, _screen('clear.jpg')) is None


def test_the_cache_is_read_and_written_under_the_routine_about_to_be_loaded(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    loaded = SimpleNamespace(path=str(Path('resources', 'routines', 'shadower', 'sunkenruins3loot.csv')))
    monkeypatch.setattr(config, 'routine', loaded, raising=False)
    cache = map_cache.MapCache()
    coming = str(Path('resources', 'routines', 'shadower', 'lockeddoorvac.csv'))
    cache.save(*SUNKEN_RUINS, WINDOW)
    assert cache.load(WINDOW, coming) is None                       # nothing cached for the new map yet
    cache.save(*LABORATORY, WINDOW, routine_path=coming)
    assert cache.load(WINDOW, coming) == LABORATORY
    assert cache.load(WINDOW) == SUNKEN_RUINS                       # the loaded routine's own is untouched
    assert sorted(p.name for p in (tmp_path / 'resources' / 'maps').iterdir()) == ['lockeddoor.json',
                                                                                    'sunkenruins3.json']


def test_capture_uses_the_pending_routine_for_the_cache(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, 'routine', SimpleNamespace(path='sunkenruins3loot.csv'), raising=False)
    cap = capture.Capture.__new__(capture.Capture)
    cap._map_cache, cap.window, cap.pending_routine = map_cache.MapCache(), WINDOW, None
    cap.save_map_cache(*SUNKEN_RUINS)
    cap.pending_routine = 'lockeddoorvac.csv'
    assert cap.load_map_cache() is None
    cap.pending_routine = None
    assert cap.load_map_cache() == SUNKEN_RUINS


def test_one_calibration_reads_and_writes_the_cache_under_one_map(tmp_path, monkeypatch):
    # the bot thread changes pending_routine at any time: a box measured for one map is saved under it
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, 'routine', SimpleNamespace(path='sunkenruins3loot.csv'), raising=False)
    cap = capture.Capture.__new__(capture.Capture)
    cap._map_cache, cap.window, cap.pending_routine = map_cache.MapCache(), WINDOW, 'lockeddoorvac.csv'
    assert cap.load_map_cache() is None            # this pass is for the Laboratory
    cap.pending_routine = None                     # the routine finished loading meanwhile
    cap.save_map_cache(*LABORATORY)
    assert [p.name for p in (tmp_path / 'resources' / 'maps').iterdir()] == ['lockeddoor.json']
