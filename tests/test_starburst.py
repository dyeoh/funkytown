"""The Lie Detector starburst notice: detection on real frames, the clicker, mouse ownership."""

import threading
from pathlib import Path

import cv2
import numpy as np
import pytest

from src.common import config
from src.detection import starburst as sb
from src.modules import starburst_clicker as sc

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'
POSITIVES = ['starburst_countdown09.jpg', 'starburst_green.jpg', 'starburst_pink.jpg', 'starburst_covered.jpg']
NEGATIVES = ['starburst_neg_effects1.jpg', 'starburst_neg_effects2.jpg', 'starburst_neg_effects3.jpg',
             'starburst_neg_jail.jpg', 'room_of_truth.jpg', 'figure_countdown_play.jpg',
             'figure_standby_window.png', 'panel_58s.jpg']


@pytest.mark.parametrize('name', POSITIVES)
def test_the_notice_is_found_in_real_frames(name):
    frame = cv2.imread(str(FIX / name))
    found = sb.find_starburst(frame)
    assert found is not None and found.score >= sb.MIN_SCORE
    x, y, w, h = found.box
    assert x <= found.centre[0] <= x + w and y <= found.centre[1] <= y + h


@pytest.mark.parametrize('name', NEGATIVES)
def test_nothing_else_looks_like_it(name):
    frame = cv2.imread(str(FIX / name))
    assert sb.find_starburst(frame) is None


def test_the_countdown_frame_click_target_is_on_the_text():
    found = sb.find_starburst(cv2.imread(str(FIX / 'starburst_countdown09.jpg')))
    assert abs(found.centre[0] - 224) <= 6 and abs(found.centre[1] - 282) <= 6   # "Activated"/"To enter" gap


def test_detector_confirms_a_confident_sighting_at_once():
    detector = sb.StarburstDetector()
    assert detector.update(cv2.imread(str(FIX / 'starburst_green.jpg')))
    assert not sb.StarburstDetector().update(cv2.imread(str(FIX / 'starburst_neg_effects1.jpg')))


# --- clicker -------------------------------------------------------------------

class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.01)


class _Capture:
    """A new frame object on every read (the clicker waits for new images)."""

    window = {'left': 100, 'top': 50}

    @property
    def frame(self):
        return np.zeros((768, 1366, 3), np.uint8)


def _sighting(cx, cy, score=0.8):
    return sb.Starburst(score=score, box=(cx - 84, cy - 72, 168, 144), centre=(cx, cy))


def _run(monkeypatch, tmp_path, script):
    """Run the clicker with find_starburst answering from SCRIPT(clicks_so_far, clock)."""
    clock, clicks = _Clock(), []
    monkeypatch.setattr(config, 'capture', _Capture(), raising=False)
    monkeypatch.setattr(sc.time, 'sleep', clock.sleep)
    monkeypatch.setattr(sc, 'find_starburst', lambda frame: script(len(clicks), clock.t))
    monkeypatch.setattr(sc, '_text_change', lambda *a: 0.0)
    monkeypatch.setattr(sc, 'release_all_keys', lambda: None)
    clicker = sc.StarburstClicker(log_dir=str(tmp_path), click=lambda xy: clicks.append((clock.t, xy)),
                                  clock=clock)
    summary = clicker.run()
    return summary, clicks


def test_clicks_once_per_move_and_never_faster_than_the_gap(monkeypatch, tmp_path):
    # the notice moves after each click; gone after the 4th
    spots = [(400, 300), (700, 200), (300, 500), (900, 400)]

    def script(n, t):
        return None if n >= 4 else _sighting(*spots[n])

    summary, clicks = _run(monkeypatch, tmp_path, script)
    assert summary['clicks'] == 4 and summary['stopped'] == 'gone'
    assert [xy for _, xy in clicks] == [(500, 350), (800, 250), (400, 550), (1000, 450)]   # + client origin
    gaps = [b - a for (a, _), (b, _) in zip(clicks, clicks[1:])]
    assert min(gaps) >= sc.MIN_CLICK_GAP_S
    assert (tmp_path / 'clicks.jsonl').exists() and (tmp_path / 'summary.json').exists()


def test_without_an_effect_it_waits_the_full_click_wait(monkeypatch, tmp_path):
    summary, clicks = _run(monkeypatch, tmp_path, lambda n, t: None if n >= 2 else _sighting(400, 300))
    assert summary['clicks'] == 2
    assert clicks[1][0] - clicks[0][0] >= sc.CLICK_WAIT_S


def test_stops_at_max_clicks(monkeypatch, tmp_path):
    summary, clicks = _run(monkeypatch, tmp_path, lambda n, t: _sighting(400 + 50 * (n % 2), 300))
    assert summary['clicks'] == sc.MAX_CLICKS and summary['stopped'] == 'max_clicks'


# --- mouse ownership -------------------------------------------------------------

def test_only_the_owner_thread_moves_the_mouse(monkeypatch):
    import src.common.vkeys as vk
    from src.common import ui_interfaces as ui

    moves = []
    monkeypatch.setattr(vk.interception, 'move_to', lambda x, y: moves.append((x, y)))
    monkeypatch.setattr(config, 'cursor_owner', threading.get_ident())
    vk.mouse_move_to(1, 2)                                  # the owner: allowed
    other = threading.Thread(target=lambda: (vk.mouse_move_to(3, 4),
                                             moves.append(('safe', ui.CursorSafety.move_cursor_safe()))))
    other.start()
    other.join()
    assert moves == [(1, 2), ('safe', False)]


def test_black_screen_wait_stops_when_aborted(monkeypatch):
    from src.modules import notifier as notifier_mod

    class Black:
        frame = np.zeros((768, 1366, 3), np.uint8)
    monkeypatch.setattr(config, 'capture', Black(), raising=False)
    assert notifier_mod.wait_black_screen(timeout=5, abort=lambda: True) is False


def test_other_threads_cannot_press_keys_while_the_mouse_is_owned(monkeypatch):
    import src.common.vkeys as vk

    pressed = []
    monkeypatch.setattr(vk.interception, 'key_down', lambda key: pressed.append(key))
    monkeypatch.setattr(config, 'cursor_owner', threading.get_ident())
    other = threading.Thread(target=lambda: vk.key_down('left'))
    other.start()
    other.join()
    vk.key_down('left')                                     # the owner may still
    assert pressed == ['left']


def test_a_stalled_capture_is_never_clicked(monkeypatch, tmp_path):
    clock, clicks = _Clock(), []
    frozen = np.zeros((768, 1366, 3), np.uint8)

    class Stalled:
        window = {'left': 0, 'top': 0}
        frame = frozen                                      # the same image forever
    monkeypatch.setattr(config, 'capture', Stalled(), raising=False)
    monkeypatch.setattr(sc.time, 'sleep', clock.sleep)
    monkeypatch.setattr(sc, 'release_all_keys', lambda: None)
    monkeypatch.setattr(sc, 'find_starburst', lambda frame: _sighting(400, 300))
    summary = sc.StarburstClicker(log_dir=str(tmp_path), click=lambda xy: clicks.append(xy), clock=clock).run()
    assert len(clicks) == 1                                 # the first (new) frame only, never the stale one again
    assert summary['stopped'] == 'timeout'
