"""The Lie Detector starburst notice: detection on real frames, the clicker, mouse ownership."""

import importlib
import json
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from src.common import config
from src.detection import starburst as sb
from src.modules import starburst_clicker as sc

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'
POSITIVES = ['starburst_countdown09.jpg', 'starburst_green.jpg', 'starburst_pink.jpg', 'starburst_covered.jpg',
             # Maple 2026-12-08: a round, soft blob, plain yellow text (the others: jagged, text in colours)
             'starburst_round.jpg', 'starburst_round_covered.jpg']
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


def _clicker(monkeypatch, tmp_path, script):
    """(clicker, clock, clicks): the notice is where SCRIPT(clicks so far, time) says, or hidden (None)."""
    clock, clicks = _Clock(), []
    nothing = _sighting(84, 72, score=0.2)                  # what the detector matches best without a notice
    monkeypatch.setattr(config, 'capture', _Capture(), raising=False)
    monkeypatch.setattr(sc.time, 'sleep', clock.sleep)
    monkeypatch.setattr(sc, 'best_match', lambda frame: script(len(clicks), clock.t) or nothing)
    monkeypatch.setattr(sc, '_text_change', lambda *a: 0.0)
    monkeypatch.setattr(sc, 'release_all_keys', lambda: None)
    clicker = sc.StarburstClicker(log_dir=str(tmp_path), click=lambda xy: clicks.append((clock.t, xy)),
                                  clock=clock)
    return clicker, clock, clicks


def _run(monkeypatch, tmp_path, script):
    """Run the clicker once and let its images reach the disk; (summary, clicks)."""
    clicker, _clock, clicks = _clicker(monkeypatch, tmp_path, script)
    summary = clicker.run()
    clicker.finish_writing()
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


def test_every_frame_looked_at_is_logged_with_a_crop(monkeypatch, tmp_path):
    # two clicks (the notice moves after the first), then it is gone
    def script(n, t):
        return None if n >= 2 else _sighting(400 + 300 * n, 300)

    summary, _clicks = _run(monkeypatch, tmp_path, script)
    lines = [json.loads(line) for line in (tmp_path / 'notice.jsonl').read_text().splitlines()]
    assert summary['frames'] == len(lines)
    assert {line['state'] for line in lines} == {sc.CLICK, sc.WAITING, sc.MISSING}
    missing = [line for line in lines if line['state'] == sc.MISSING]
    assert all(line['score'] == 0.2 for line in missing)     # the score is logged under the threshold too
    left, top = sb.NOTICE_PAD[:2]
    assert all(line['crop_at'] == [700 - 84 - left, 300 - 72 - top] for line in missing if line['crop'])
    on_disk = sorted(path.name for path in tmp_path.glob('notice_*.png'))
    assert on_disk and on_disk == sorted(line['crop'] for line in lines if line['crop'])
    assert summary['crops'] == len(on_disk)
    clicked = [json.loads(line) for line in (tmp_path / 'clicks.jsonl').read_text().splitlines()]
    for click in clicked:
        assert {'cursor_before', 'cursor_after', 'click_took_s', 'crop_at'} <= set(click)
        assert lines[click['frame']]['state'] == sc.CLICK
        assert (tmp_path / f"click{click['n']:02d}.png").exists()
    first = clicked[0]                                      # its effect: the notice moved 300 px
    assert first['effect'] == 'moved' and first['effect_box'] == [700 - 84, 300 - 72, 168, 144]
    assert lines[first['effect_frame']]['box'] == first['effect_box']
    assert (tmp_path / 'click01_after.png').exists()
    assert summary['started_at'] is not None


def test_the_crops_of_one_notice_are_capped(monkeypatch, tmp_path):
    monkeypatch.setattr(sc, 'NOTICE_CROPS_MAX', 5)
    summary, _clicks = _run(monkeypatch, tmp_path, lambda n, t: None if n >= 1 else _sighting(400, 300))
    assert summary['crops'] == len(list(tmp_path.glob('notice_*.png'))) == 5
    assert summary['frames'] > 5


def test_a_short_drop_out_is_not_gone(monkeypatch, tmp_path):
    # hidden for half a second (damage numbers over the text), back, and really gone from 3 s on
    def script(n, t):
        hidden = 0.3 <= t < 0.8 or t >= 3.0
        return None if hidden else _sighting(400, 300)

    summary, _clicks = _run(monkeypatch, tmp_path, script)
    assert summary['stopped'] == 'gone' and summary['runs'] == 1
    assert summary['gone_after_s'] >= 2.9 + sc.GONE_S


def test_a_second_run_keeps_the_gap_and_the_limits(monkeypatch, tmp_path):
    monkeypatch.setattr(sc, 'GONE_S', 0.2)                  # "gone" before the click gap is over

    def script(n, t):
        return None if 0.1 <= t < 0.4 or t >= 5.0 else _sighting(400, 300)

    clicker, clock, clicks = _clicker(monkeypatch, tmp_path, script)
    assert clicker.run()['stopped'] == 'gone' and len(clicks) == 1
    assert clock.t < clicks[0][0] + sc.MIN_CLICK_GAP_S       # the notice is back before the gap is over
    summary = clicker.run()
    assert summary['runs'] == 2 and summary['clicks'] == len(clicks) >= 2
    assert clicks[1][0] - clicks[0][0] >= sc.MIN_CLICK_GAP_S
    clock.t = sc.MAX_RUN_S + 5.0
    assert clicker.run()['stopped'] == 'timeout'             # the 60 s count over the whole notice
    clicker.finish_writing()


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
    monkeypatch.setattr(sc, 'best_match', lambda frame: _sighting(400, 300))
    summary = sc.StarburstClicker(log_dir=str(tmp_path), click=lambda xy: clicks.append(xy), clock=clock).run()
    assert len(clicks) == 1                                 # the first (new) frame only, never the stale one again
    assert summary['stopped'] == 'timeout'


# --- the notifier at a notice ------------------------------------------------------

class _Mixer:
    """An AudioPlayer that only notes what it was asked."""

    def __init__(self, events):
        self._events = events

    def load(self, path):
        pass

    def set_volume(self, volume):
        pass

    def play(self, loops=0):
        self._events.append('siren on')

    def stop(self):
        self._events.append('siren off')


_FRAME = np.full((768, 1366, 3), 90, np.uint8)


class _Notice:
    """A Notifier that has just seen the notice; what it does is noted in ``events``."""

    def __init__(self, monkeypatch, tmp_path, followed_by=((None, None, None),)):
        self.mod = importlib.import_module('src.modules.notifier')
        self.events, self.watched = [], []
        self.sms_sent, self.before_saved = threading.Event(), threading.Event()
        self.stop_recording = None
        fake = self.fake = self.mod.Notifier.__new__(self.mod.Notifier)
        fake._starburst_detector = SimpleNamespace(update=lambda frame: True, last=_sighting(648, 438))
        fake._recent_frames = deque([(1.0, 0.99, _FRAME), (1.05, 1.04, _FRAME)])
        fake.mixer = _Mixer(self.events)
        follow = list(followed_by)
        monkeypatch.setattr(config, 'cursor_owner', None, raising=False)
        monkeypatch.setattr(self.mod, 'release_all_keys', lambda: None)
        monkeypatch.setattr(self.mod.config.state_manager, 'set_state', lambda state: None)
        monkeypatch.setattr(self.mod.debug_shots, 'save', lambda *a, **k: None)
        monkeypatch.setattr(self.mod.debug_shots, 'new_minigame_session', lambda family: str(tmp_path))
        monkeypatch.setattr(self.mod, '_freeze_evidence', lambda reason: None)
        monkeypatch.setattr(self.mod, 'notify_number', lambda message: self.sms_sent.set())
        monkeypatch.setattr(self.mod, '_save_notice_evidence', self._note_evidence)
        monkeypatch.setattr(fake, '_record_starburst', self._note_recording, raising=False)
        monkeypatch.setattr(fake, '_watch_after_starburst',
                            lambda may_return: self.watched.append(may_return) or follow.pop(0),
                            raising=False)
        monkeypatch.setattr(fake, '_after_starburst',
                            lambda opened, resume, stop: self.events.append(('hand over', opened[0])),
                            raising=False)
        monkeypatch.setattr(fake, '_alert', self._waits_for_a_key, raising=False)

    def clicker(self, monkeypatch, stopped=('gone',)):
        """Replace the clicker: each run notes itself and stops for the next reason of STOPPED."""
        reasons, events = list(stopped), self.events

        class Clicker:
            def __init__(self, log_dir):
                self.log_dir = log_dir

            def run(self):
                events.append(('clicking', config.cursor_owner == threading.get_ident()))
                return {'clicks': 5, 'stopped': reasons.pop(0)}
        monkeypatch.setattr(self.mod, 'StarburstClicker', Clicker)

    def _note_recording(self, session, stop):
        self.stop_recording = stop
        self.events.append('recording')

    def _note_evidence(self, session, frame, before, detection):
        self.evidence_thread = threading.get_ident()
        self.events.append(('evidence', len(before)))
        self.before_saved.set()

    @staticmethod
    def _waits_for_a_key(*args, **kwargs):
        raise AssertionError('_alert waits for the Start/stop key: the notice would run out unclicked')


def test_the_notice_is_clicked_without_waiting_for_a_key(monkeypatch, tmp_path):
    # Maple 2026-12-08: the siren call waited for Start/stop, so the 60 s notice was never clicked.
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)

    assert notice.fake._handle_starburst(_FRAME) is True

    assert notice.before_saved.wait(2.0)
    main = [e for e in notice.events if e != ('evidence', 2)]
    assert main == ['siren on', 'recording', ('clicking', True), 'siren off', ('hand over', None)]
    assert config.cursor_owner is None
    assert notice.sms_sent.wait(2.0)                         # the SMS still goes out, off this thread


def test_the_evidence_is_written_by_another_thread(monkeypatch, tmp_path):
    # the detection frame, the rolling buffer and the frames before: none of it may hold up a click
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)
    notice.fake._handle_starburst(_FRAME)
    assert notice.before_saved.wait(2.0)
    assert notice.evidence_thread != threading.get_ident()


def test_without_a_round_folder_the_notice_is_still_clicked(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)

    def disk_full(family):
        raise OSError('disk full')
    monkeypatch.setattr(notice.mod.debug_shots, 'new_minigame_session', disk_full)

    assert notice.fake._handle_starburst(_FRAME) is True
    assert ('clicking', True) in notice.events


def test_a_notice_that_comes_back_is_clicked_again(monkeypatch, tmp_path):
    back = ('notice', _FRAME, None)
    notice = _Notice(monkeypatch, tmp_path, followed_by=[back, ('variant', _FRAME, 'figure')])
    notice.clicker(monkeypatch, stopped=['gone', 'gone'])

    notice.fake._handle_starburst(_FRAME)

    main = [e for e in notice.events if e != ('evidence', 2)]
    assert main == ['siren on', 'recording', ('clicking', True), ('clicking', True), 'siren off',
                    ('hand over', 'variant')]
    assert notice.watched == [True, True]


def test_a_clicker_that_gave_up_is_not_sent_back(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch, stopped=['max_clicks'])
    notice.fake._handle_starburst(_FRAME)
    assert notice.watched == [False]                         # the notice on screen is not "back"


def test_a_failing_clicker_gives_the_mouse_back_and_stops_the_siren(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)

    class Clicker:
        def __init__(self, log_dir):
            pass

        def run(self):
            raise RuntimeError('capture gone')
    monkeypatch.setattr(notice.mod, 'StarburstClicker', Clicker)

    with pytest.raises(RuntimeError):
        notice.fake._handle_starburst(_FRAME)

    assert [e for e in notice.events if e != ('evidence', 2)][-1] == 'siren off'
    assert config.cursor_owner is None


def test_a_dead_sound_device_does_not_stop_the_clicks(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)

    def no_device(loops=0):
        raise OSError('no audio device')
    monkeypatch.setattr(notice.fake.mixer, 'play', no_device)

    assert notice.fake._handle_starburst(_FRAME) is True
    assert ('clicking', True) in notice.events


# --- what follows the clicks --------------------------------------------------------

def _follower(monkeypatch):
    """A Notifier for the hand-over: no detector sees anything unless a test says so."""
    notifier_mod = importlib.import_module('src.modules.notifier')
    fake = notifier_mod.Notifier.__new__(notifier_mod.Notifier)
    nothing = SimpleNamespace(update=lambda frame: False)
    fake._captcha_detector, fake._jail_detector = nothing, nothing
    fake._variant_detector = SimpleNamespace(update=lambda frame: None)
    fake._starburst_detector = SimpleNamespace(update=lambda frame: True)
    fake.room_change_threshold = 0.9
    fake.STARBURST_FOLLOW_S = 0.2
    states = []
    monkeypatch.setattr(config, 'capture', SimpleNamespace(frame=_FRAME), raising=False)
    monkeypatch.setattr(notifier_mod.config.state_manager, 'set_state',
                        lambda state: states.append(state.value))
    return notifier_mod, fake, states


class _NewFrames:
    """A capture with a new image on every read."""

    @property
    def frame(self):
        return _FRAME.copy()


def test_the_watch_sees_the_notice_again_only_when_it_may(monkeypatch):
    _mod, fake, _states = _follower(monkeypatch)
    monkeypatch.setattr(config, 'capture', _NewFrames(), raising=False)
    assert fake._watch_after_starburst(may_return=True)[0] == fake.NOTICE_BACK
    assert fake._watch_after_starburst(may_return=False) == (None, None, None)


def test_one_frame_that_looks_like_the_notice_is_not_the_notice_back(monkeypatch):
    _mod, fake, _states = _follower(monkeypatch)
    monkeypatch.setattr(config, 'capture', _NewFrames(), raising=False)
    looks = iter([True])                                    # one frame (a window opening), never again
    fake._starburst_detector = SimpleNamespace(update=lambda frame: next(looks, False))
    assert fake._watch_after_starburst(may_return=True) == (None, None, None)


def test_the_full_screen_recording_stops_when_a_minigame_takes_over(monkeypatch):
    _mod, fake, _states = _follower(monkeypatch)
    took_over = []
    monkeypatch.setattr(fake, '_on_variant', lambda family, frame: took_over.append(family), raising=False)
    stop = threading.Event()
    fake._after_starburst((fake.VARIANT, _FRAME, 'figure'), True, stop)
    assert took_over == ['figure'] and stop.is_set()


def test_the_full_screen_recording_runs_on_when_nothing_opened(monkeypatch):
    _mod, fake, states = _follower(monkeypatch)
    stop = threading.Event()
    fake._after_starburst((None, None, None), True, stop)
    assert not stop.is_set()
    assert states == ['Enabled']                             # and the bot farms again


def test_the_recording_ends_early_once_told(monkeypatch, tmp_path):
    from src.modules import burst_recorder as br
    monkeypatch.setattr(config, 'capture', _NewFrames(), raising=False)
    stop = threading.Event()
    stop.set()
    recorder = br.BurstRecorder(root=str(tmp_path))
    saved = recorder.run('starburst', until=time.perf_counter() + 30.0, full_frame=True, stop=stop)
    assert saved == 0 and (tmp_path / 'frames.jsonl').exists()


def test_the_evidence_of_a_notice_is_written_with_its_times(monkeypatch, tmp_path):
    notifier_mod = importlib.import_module('src.modules.notifier')
    kept = []
    monkeypatch.setattr(notifier_mod.debug_shots, 'save',
                        lambda category, label, frame: kept.append(category))
    monkeypatch.setattr(notifier_mod, '_freeze_evidence', kept.append)
    detection = {'detected_at': 10.0, 'score': 0.85, 'box': [564, 366, 168, 144], 'resume': True}
    before = [(9.5, 9.49, _FRAME), (9.9, 9.89, _FRAME)]

    notifier_mod._save_notice_evidence(str(tmp_path), _FRAME, before, detection)

    lines = [json.loads(line) for line in (tmp_path / 'before.jsonl').read_text().splitlines()]
    assert [line['s_before_detection'] for line in lines] == [0.5, 0.1]
    assert [line['captured_at'] for line in lines] == [9.49, 9.89]
    assert all((tmp_path / line['file']).exists() for line in lines)
    assert (tmp_path / 'detected.png').exists()
    assert json.loads((tmp_path / 'detection.json').read_text())['detected_at'] == 10.0
    assert kept == ['starburst', 'lie_starburst']           # the debug shot and the rolling buffer, as before


# --- near misses while farming ------------------------------------------------------

def _near_miss(monkeypatch, score):
    notifier_mod = importlib.import_module('src.modules.notifier')
    fake = notifier_mod.Notifier.__new__(notifier_mod.Notifier)
    fake._starburst_detector = SimpleNamespace(update=lambda frame: False,
                                               best=_sighting(400, 300, score=score))
    saved = []
    monkeypatch.setattr(notifier_mod.debug_shots, 'save',
                        lambda category, label, frame, **k: saved.append((category, label, frame.shape[:2])))
    return fake, saved


def test_a_near_miss_keeps_a_crop_of_the_match(monkeypatch):
    fake, saved = _near_miss(monkeypatch, 0.52)
    assert fake._handle_starburst(_FRAME) is False
    left, top, right, bottom = sb.NOTICE_PAD
    assert saved == [('starburst_near', 'score052_x0400_y0300', (144 + top + bottom, 168 + left + right))]


def test_near_misses_are_kept_at_most_once_in_a_while(monkeypatch):
    fake, saved = _near_miss(monkeypatch, 0.55)
    fake._handle_starburst(_FRAME)
    fake._handle_starburst(_FRAME)
    assert len(saved) == 1
    fake._near_miss_at -= fake.NEAR_MISS_EVERY_S
    fake._handle_starburst(_FRAME)
    assert len(saved) == 2


def test_an_ordinary_frame_is_not_a_near_miss(monkeypatch):
    fake, saved = _near_miss(monkeypatch, 0.43)             # the best any frame without a notice has scored
    fake._handle_starburst(_FRAME)
    assert saved == []
