"""After a minigame round: the pass notice is closed and farming goes on (Maple 2026-12-09).

The Violetta solver passed, the game showed "You have successfully passed the
Lie Detector test" and nothing closed it: the bot sat stopped for over an hour.
"""

import importlib
import json
import threading
from pathlib import Path

import cv2
import numpy as np
import pytest
from src.common.bot_state import BotState
from src.detection import lie_detector_variants as lv
from src.game import lie_detector as ld
from src.modules import round_watch as rw

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'
NOTICE_AT = (480, 320)          # where the box was cut from the 1366x768 client
OK_CENTRE = (683, 427)
CLIENT = (100, 50)


def _scene(seed=0):
    return np.random.default_rng(seed).integers(0, 120, (768, 1366, 3), dtype=np.uint8)


def _with_notice(seed=0):
    frame = _scene(seed)
    box = cv2.imread(str(FIX / 'passed_notice_violetta.png'))
    x, y = NOTICE_AT
    frame[y:y + box.shape[0], x:x + box.shape[1]] = box
    return frame


def _with_window(family='violetta', at=(500, 300)):
    frame = _scene()
    sprite = cv2.imread(str(Path(lv.ASSET_DIR) / lv.TITLE_FILES[family]), cv2.IMREAD_UNCHANGED)
    h, w = sprite.shape[:2]
    alpha = sprite[..., 3:4].astype(np.float32) / 255
    x, y = at
    under = frame[y:y + h, x:x + w]
    frame[y:y + h, x:x + w] = (sprite[..., :3] * alpha + under * (1 - alpha)).astype(np.uint8)
    return frame


# --- the finder on the minigame's own notice ---------------------------------------


def test_the_minigame_pass_notice_is_found_in_the_whole_frame_and_in_the_middle():
    frame = _with_notice()
    whole = ld.find_pass_notice(frame)
    middle = ld.find_pass_notice(frame, region=(341, 192, 1024, 576))
    assert whole == middle
    assert abs(whole[0] - OK_CENTRE[0]) <= 2 and abs(whole[1] - OK_CENTRE[1]) <= 2


def test_a_region_without_the_notice_finds_nothing():
    assert ld.find_pass_notice(_with_notice(), region=(0, 0, 400, 300)) is None
    assert ld.find_pass_notice(_with_notice(), region=(0, 0, 10, 10)) is None      # smaller than the button


def test_the_text_line_check_holds_while_the_notice_is_up_and_fails_once_it_has_gone():
    assert ld.pass_notice_at(_with_notice(), OK_CENTRE) is True
    assert ld.pass_notice_at(_scene(), OK_CENTRE) is False
    assert ld.pass_notice_at(_with_notice(), (OK_CENTRE[0], OK_CENTRE[1] + 150)) is False


def test_a_cursor_resting_on_the_ok_button_does_not_hide_the_text_line():
    frame = _with_notice()
    frame[OK_CENTRE[1]:OK_CENTRE[1] + 30, OK_CENTRE[0]:OK_CENTRE[0] + 24] = 255     # the hand cursor
    assert ld.pass_notice_at(frame, OK_CENTRE) is True


# --- RoundWatch ------------------------------------------------------------------------


class _Clock:
    """perf_counter and sleep on one fake clock: no test waits for real time."""

    def __init__(self):
        self.now = 1000.0

    def perf_counter(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(seconds, 0.001)


class _Pic(str):
    """A frame that is only a name ('plain', 'window', 'notice', 'jail') with a screen's size."""

    shape = (768, 1366, 3)


class _Screen:
    """A stand-in for config.capture: tests set ``state`` and the frame follows."""

    window = {'left': CLIENT[0], 'top': CLIENT[1]}

    def __init__(self, state='plain'):
        self.state = state

    @property
    def frame(self):
        return _Pic(self.state)


class _Solver:
    """A solver thread that is alive until the clock passes ``until``."""

    def __init__(self, clock, until):
        self._clock, self._until = clock, until

    def is_alive(self):
        return self._clock.now < self._until


@pytest.fixture
def rig(monkeypatch):
    """(clock, screen, log): a faked screen whose state names what is on it, and the mouse calls made."""
    clock, screen, log = _Clock(), _Screen(), []
    monkeypatch.setattr(rw, 'time', clock)
    monkeypatch.setattr(rw.config, 'capture', screen, raising=False)
    monkeypatch.setattr(rw.config, 'cursor_owner', None, raising=False)
    monkeypatch.setattr(rw, 'window_rect',
                        lambda frame, family, last=None: (463, 225, 441, 318) if frame == 'window' else None)
    monkeypatch.setattr(rw, 'find_pass_notice',
                        lambda frame, region=None: OK_CENTRE if frame == 'notice' else None)
    monkeypatch.setattr(rw, 'pass_notice_at', lambda frame, ok: frame == 'notice')
    monkeypatch.setattr(rw, 'mouse_move_to', lambda x, y: log.append(('move', x, y, clock.now)))

    def click(count=1):
        log.append(('click', clock.now, rw.config.cursor_owner))
        if getattr(screen, 'click_closes', True):
            screen.state = 'plain'
    monkeypatch.setattr(rw, 'mouse_left_click', click)
    return clock, screen, log


def _clicks(log):
    return [entry for entry in log if entry[0] == 'click']


def test_the_notice_is_closed_with_one_click_on_its_ok_button(rig):
    clock, screen, log = rig
    screen.state = 'notice'
    outcome = rw.RoundWatch('violetta', clock.now).run()
    assert outcome['outcome'] == rw.PASSED and outcome['clicks'] == 1
    assert outcome['notice_ok'] == list(OK_CENTRE)
    moves = [entry for entry in log if entry[0] == 'move']
    assert moves[0][1:3] == (CLIENT[0] + OK_CENTRE[0], CLIENT[1] + OK_CENTRE[1])
    assert _clicks(log)[0][2] == threading.get_ident()      # clicked as the mouse's owner
    assert rw.config.cursor_owner is None                   # and handed back


def test_nothing_looks_at_the_screen_while_the_solver_runs(rig, monkeypatch):
    clock, screen, _log = rig
    screen.state = 'notice'
    looked_at = []
    monkeypatch.setattr(rw, 'window_rect', lambda frame, family, last=None: looked_at.append(clock.now))
    solver = _Solver(clock, until=clock.now + 40.0)
    outcome = rw.RoundWatch('figure', clock.now, solver=solver).run()
    assert outcome['outcome'] == rw.PASSED
    assert min(looked_at) >= 1040.0


def test_a_notice_on_one_look_only_is_not_touched(rig, monkeypatch):
    clock, screen, log = rig
    looks = []

    def find(frame, region=None):
        looks.append(1)
        return OK_CENTRE if len(looks) == 3 else None       # one look, then gone again
    monkeypatch.setattr(rw, 'find_pass_notice', find)
    outcome = rw.RoundWatch('violetta', clock.now).run()
    assert outcome['outcome'] == rw.NONE and log == []


def test_a_notice_that_moved_between_looks_is_counted_from_its_new_place(rig, monkeypatch):
    clock, _screen, log = rig
    places = iter([(683, 427), (300, 200), (300, 200)])
    monkeypatch.setattr(rw, 'find_pass_notice', lambda frame, region=None: next(places, None))
    monkeypatch.setattr(rw, 'pass_notice_at', lambda frame, ok: not _clicks(log))
    outcome = rw.RoundWatch('violetta', clock.now).run()
    assert outcome['outcome'] == rw.PASSED and outcome['notice_ok'] == [300, 200]


def test_a_notice_someone_else_closes_while_the_cursor_travels_is_not_clicked(rig, monkeypatch):
    clock, screen, log = rig
    screen.state = 'notice'

    def move(x, y):
        log.append(('move', x, y, clock.now))
        screen.state = 'plain'                              # a human clicked OK just now
    monkeypatch.setattr(rw, 'mouse_move_to', move)
    outcome = rw.RoundWatch('violetta', clock.now).run()
    assert _clicks(log) == []                               # something else may be under the cursor
    assert outcome['outcome'] == rw.PASSED and outcome['clicks'] == 0


def test_a_notice_that_will_not_close_gets_three_spaced_clicks_and_no_more(rig):
    clock, screen, log = rig
    screen.state = 'notice'
    screen.click_closes = False
    outcome = rw.RoundWatch('violetta', clock.now).run()
    times = [entry[1] for entry in _clicks(log)]
    assert outcome['outcome'] == rw.NONE and outcome['clicks'] == rw.CLICKS == len(times)
    assert all(later - earlier >= rw.CLICK_GAP_S for earlier, later in zip(times, times[1:], strict=False))
    assert rw.config.cursor_owner is None


def test_the_room_of_truth_after_the_window_has_gone_is_a_jailing_and_nothing_is_clicked(rig):
    clock, screen, log = rig
    asked = []

    def is_jail(frame):
        asked.append(frame)
        return frame == 'jail'
    screen.state = 'window'
    watch = rw.RoundWatch('figure', clock.now, is_jail=is_jail,
                          on_look=lambda: setattr(screen, 'state', 'jail') if clock.now > 1003.0 else None)
    outcome = watch.run()
    assert outcome['outcome'] == rw.JAILED and watch.jail_frame == 'jail' and log == []
    assert 'window' not in asked                            # not asked while the minigame is still up


def test_a_title_lookalike_on_one_look_does_not_restart_the_wait_or_hide_the_jail(rig, monkeypatch):
    clock, screen, _log = rig
    looks = []

    def window(frame, family, last=None):
        looks.append(clock.now)
        return (463, 225, 441, 318) if len(looks) == 8 else None       # an effect, once, 2 s in
    monkeypatch.setattr(rw, 'window_rect', window)
    outcome = rw.RoundWatch('violetta', clock.now).run()
    assert outcome['outcome'] == rw.NONE
    assert rw.AFTER_WINDOW_S <= outcome['ended_at_s'] <= rw.AFTER_WINDOW_S + 1.0    # from the first look

    looks.clear()
    clock.now = 1000.0
    watch = rw.RoundWatch('violetta', clock.now, is_jail=lambda frame: len(looks) == 8)
    assert watch.run()['outcome'] == rw.JAILED                         # asked on that very look


def test_a_window_that_is_really_back_restarts_the_wait(rig):
    clock, screen, _log = rig

    def stage():
        screen.state = 'window' if 1005.0 < clock.now < 1015.0 else 'plain'
    outcome = rw.RoundWatch('violetta', clock.now, on_look=stage).run()
    assert outcome['outcome'] == rw.NONE
    assert 15.0 + rw.AFTER_WINDOW_S <= outcome['ended_at_s'] <= 16.0 + rw.AFTER_WINDOW_S


def test_nothing_within_twenty_seconds_of_the_window_going_ends_the_watch(rig):
    clock, _screen, log = rig
    outcome = rw.RoundWatch('violetta', clock.now).run()
    assert outcome['outcome'] == rw.NONE and log == []
    assert rw.AFTER_WINDOW_S <= outcome['ended_at_s'] <= rw.AFTER_WINDOW_S + 1.0
    assert outcome['window_gone_at_s'] is not None


def test_a_window_that_stays_up_ends_the_watch_two_minutes_after_detection(rig):
    clock, screen, _log = rig
    screen.state = 'window'
    outcome = rw.RoundWatch('figure', clock.now).run()
    assert outcome['outcome'] == rw.NONE
    assert rw.WAIT_S <= outcome['ended_at_s'] <= rw.WAIT_S + 1.0


def test_a_mouse_someone_else_holds_is_not_taken(rig, monkeypatch):
    clock, screen, log = rig
    screen.state = 'notice'
    monkeypatch.setattr(rw.config, 'cursor_owner', 12345, raising=False)       # a solver that never let go
    outcome = rw.RoundWatch('violetta', clock.now).run()
    assert outcome['outcome'] == rw.NONE and log == []
    assert rw.config.cursor_owner == 12345


def test_an_error_ends_as_nothing_seen_with_the_mouse_released(rig, monkeypatch):
    clock, screen, _log = rig
    screen.state = 'notice'

    def broken(count=1):
        raise OSError('driver gone')
    monkeypatch.setattr(rw, 'mouse_left_click', broken)
    outcome = rw.RoundWatch('violetta', clock.now).run()
    assert outcome['outcome'] == rw.NONE and 'driver gone' in outcome['error']
    assert rw.config.cursor_owner is None


def test_the_silence_key_is_looked_at_all_through_the_wait(rig):
    clock, _screen, _log = rig
    seen = []
    solver = _Solver(clock, until=clock.now + 10.0)
    rw.RoundWatch('figure', clock.now, solver=solver, on_look=lambda: seen.append(clock.now)).run()
    gaps = [later - earlier for earlier, later in zip(seen, seen[1:], strict=False)]
    assert max(gaps) <= 0.11 and seen[0] <= 1000.0 and seen[-1] >= 1029.0


def test_the_real_finder_closes_the_real_notice_after_the_real_window(monkeypatch):
    # nothing faked but the clock, the capture and the mouse
    clock, log = _Clock(), []
    frames = {'window': _with_window(), 'plain': _scene(), 'notice': _with_notice()}
    screen = type('S', (), {'window': {'left': 0, 'top': 0}, 'frame': frames['window']})()
    monkeypatch.setattr(rw, 'time', clock)
    monkeypatch.setattr(rw.config, 'capture', screen, raising=False)
    monkeypatch.setattr(rw.config, 'cursor_owner', None, raising=False)
    monkeypatch.setattr(rw, 'mouse_move_to', lambda x, y: log.append(('move', x, y)))

    def click(count=1):
        log.append(('click',))
        screen.frame = frames['plain']
    monkeypatch.setattr(rw, 'mouse_left_click', click)

    def stage():
        if screen.frame is frames['window'] and clock.now > 1002.0:
            screen.frame = frames['notice']
    outcome = rw.RoundWatch('violetta', clock.now, on_look=stage).run()
    assert outcome['outcome'] == rw.PASSED and outcome['clicks'] == 1
    assert abs(log[0][1] - OK_CENTRE[0]) <= 2 and abs(log[0][2] - OK_CENTRE[1]) <= 2
    assert outcome['window_gone_at_s'] is not None


def test_the_outcome_is_written_beside_the_round(tmp_path):
    rw.write_outcome(str(tmp_path), {'outcome': rw.PASSED, 'clicks': 1})
    assert json.loads((tmp_path / rw.OUTCOME_FILE).read_text())['outcome'] == 'passed'
    rw.write_outcome(str(tmp_path / 'missing'), {'outcome': rw.NONE})          # only logs


# --- the Notifier after a round --------------------------------------------------------


class _Mixer:
    def __init__(self, events):
        self._events = events

    def stop(self):
        self._events.append('siren off')


@pytest.fixture
def after(monkeypatch, tmp_path):
    """A bare Notifier whose round ends as ``after.outcome`` says; ``after.events`` is what it did."""
    nm = importlib.import_module('src.modules.notifier')
    fake = nm.Notifier.__new__(nm.Notifier)
    events = []
    state = {'now': BotState.IDLE, 'key': False}
    box = type('After', (), {})()
    box.nm, box.fake, box.events, box.state, box.folder = nm, fake, events, state, tmp_path
    box.outcome = {'outcome': rw.PASSED, 'clicks': 1}
    box.jail_frame = None
    box.held_by = None

    class Watch:
        def __init__(self, family, detected_at, solver=None, is_jail=None, on_look=None):
            self.jail_frame = box.jail_frame
            self._on_look = on_look

        def run(self):
            events.append(('hotkeys during the wait', nm.config.listener.enabled))
            self._on_look()
            return dict(box.outcome)

    manager = type('M', (), {'state': property(lambda self: state['now']),
                             'set_state': lambda self, s: (events.append(s.value), state.update(now=s))})()
    monkeypatch.setattr(nm.config, 'state_manager', manager)
    listener = type('L', (), {'enabled': True, 'config': {'Start/stop': 'f9'}})()
    monkeypatch.setattr(nm.config, 'listener', listener, raising=False)
    monkeypatch.setattr(nm.key_state, 'is_pressed', lambda key: state['key'])
    monkeypatch.setattr(nm, 'RoundWatch', Watch)
    monkeypatch.setattr(nm.time, 'sleep', lambda s: events.append(('sleep', round(s, 1))) if s > 0 else None)
    fake.mixer = _Mixer(events)
    fake._jail_detector = type('J', (), {'update': lambda self, frame: False})()
    monkeypatch.setattr(fake, '_ping', lambda name, volume=0.5: events.append(name))
    monkeypatch.setattr(fake, '_stop_jailed', lambda frame: events.append(('jailed', frame)))
    monkeypatch.setattr(fake, '_wait_for_stop_key', lambda: events.append('wait for a human'))
    monkeypatch.setattr(fake, '_not_clear_to_farm', lambda: box.held_by)
    box.run = lambda resume=True: fake._after_variant('violetta', str(tmp_path), None, resume, 0.0)
    box.written = lambda: json.loads((tmp_path / rw.OUTCOME_FILE).read_text())
    return box



def test_a_passed_round_silences_the_siren_and_farms_again(after, on_farming_map):
    after.run(resume=True)
    assert after.events == [('hotkeys during the wait', False), 'siren off', 'ding', 'Enabled']
    assert after.nm.config.listener.enabled is True
    assert after.written()['resumed'] is True and after.written()['outcome'] == 'passed'


def test_a_bot_that_was_not_farming_is_left_stopped_after_a_pass(after):
    after.run(resume=False)
    assert 'Enabled' not in after.events and 'wait for a human' not in after.events
    assert 'siren off' in after.events and after.written()['resumed'] is False


def test_a_pass_with_something_still_on_screen_does_not_farm_and_keeps_calling_a_human(after):
    after.held_by = 'a captcha panel is on screen'
    after.run(resume=True)
    assert 'Enabled' not in after.events and 'siren off' not in after.events
    assert after.events[-1] == 'wait for a human'
    assert after.written()['held_by'] == 'a captcha panel is on screen'


def test_a_jailing_after_a_minigame_goes_to_the_jail_alert(after):
    after.outcome = {'outcome': rw.JAILED, 'clicks': 0}
    after.jail_frame = 'the jail'
    after.run(resume=True)
    assert after.events[-2:] == ['siren off', ('jailed', 'the jail')]
    assert 'Enabled' not in after.events and after.written()['outcome'] == 'jailed'


def test_no_notice_and_no_jail_waits_for_a_human_with_the_siren_on(after):
    after.outcome = {'outcome': rw.NONE, 'clicks': 0}
    after.run(resume=True)
    assert after.events == [('hotkeys during the wait', False), 'wait for a human']
    assert after.nm.config.listener.enabled is True


def test_start_stop_silences_the_siren_and_the_notice_is_still_closed_and_farming_resumed(after, on_farming_map):
    after.state['key'] = True
    after.run(resume=True)
    assert after.events.count('siren off') >= 1 and after.events.index('siren off') == 1
    assert 'Enabled' in after.events
    assert after.written()['silenced_by_key'] is True
    assert after.nm.config.listener.enabled is True


def test_a_siren_already_silenced_is_not_waited_on_again(after):
    after.state['key'] = True
    after.outcome = {'outcome': rw.NONE, 'clicks': 0}
    after.run(resume=True)
    assert 'wait for a human' not in after.events and 'Enabled' not in after.events


def test_the_hotkeys_come_back_when_the_round_handling_fails(after, monkeypatch):
    def broken(frame):
        raise RuntimeError('alert failed')
    after.outcome = {'outcome': rw.JAILED, 'clicks': 0}
    monkeypatch.setattr(after.fake, '_stop_jailed', broken)
    after.run()                                             # the Notifier's thread outlives it
    assert after.nm.config.listener.enabled is True


def _clear_check(monkeypatch, frame, state=BotState.IDLE, owner=None):
    nm = importlib.import_module('src.modules.notifier')
    fake = nm.Notifier.__new__(nm.Notifier)
    monkeypatch.setattr(nm.config, 'state_manager', type('M', (), {'state': state})())
    monkeypatch.setattr(nm.config, 'cursor_owner', owner, raising=False)
    monkeypatch.setattr(nm.config, 'capture', type('C', (), {'frame': frame})(), raising=False)
    return nm, fake._not_clear_to_farm()


def test_farming_may_start_again_on_a_clean_screen(monkeypatch):
    assert _clear_check(monkeypatch, _scene())[1] is None


def test_farming_does_not_start_with_a_minigame_window_a_panel_another_state_or_a_busy_mouse(monkeypatch):
    assert 'minigame' in _clear_check(monkeypatch, _with_window('figure'))[1]
    assert 'not idle' in _clear_check(monkeypatch, _scene(), state=BotState.ENABLED)[1]
    assert 'mouse' in _clear_check(monkeypatch, _scene(), owner=7)[1]
    assert 'no picture' in _clear_check(monkeypatch, None)[1]
    nm = importlib.import_module('src.modules.notifier')
    monkeypatch.setattr(nm.captcha_panel, 'find_panel', lambda frame: (0.99, (10, 10)))
    assert 'captcha' in _clear_check(monkeypatch, _scene())[1]


# --- a figure round: the SUCCESS banner, and no notice (Maple 2026-12-10) ---------------


class _SolverWith(_Solver):
    """A solver thread that also tells its result once it has ended."""

    def __init__(self, clock, until, result):
        super().__init__(clock, until)
        self._result = result

    def result(self):
        return None if self.is_alive() else self._result


def _figure_round(rig, result='success', window_for=26.0, after=None, **kwargs):
    """A figure round whose window closes with the solver's end; AFTER(seconds since) sets the screen."""
    clock, screen, log = rig
    start = clock.now
    screen.state = 'window'

    def stage():
        since = clock.now - start - window_for
        if since < 0:
            return
        screen.state = (after(since) if after else None) or 'plain'
    solver = _SolverWith(clock, until=start + window_for, result=result)
    watch = rw.RoundWatch('figure', start, solver=solver, on_look=stage, **kwargs)
    return watch, watch.run(), log


def test_a_figure_round_the_solver_saw_passed_is_passed_without_a_notice(rig):
    _watch, outcome, log = _figure_round(rig)
    assert outcome['outcome'] == rw.PASSED and outcome['passed_by'] == rw.BY_BANNER
    assert outcome['solver_result'] == 'success' and outcome['clicks'] == 0 and log == []
    gone = outcome['window_gone_at_s']
    assert rw.BANNER_WAIT_S <= outcome['ended_at_s'] - gone <= rw.BANNER_WAIT_S + 1.0


def test_the_room_of_truth_wins_over_the_banner(rig):
    watch, outcome, _log = _figure_round(rig, after=lambda since: 'jail' if since > 4.0 else None,
                                         is_jail=lambda frame: frame == 'jail')
    assert outcome['outcome'] == rw.JAILED and outcome['passed_by'] is None
    assert watch.jail_frame == 'jail'


def test_a_notice_after_the_banner_is_still_closed(rig):
    log = rig[2]

    def notice_until_clicked(since):
        return 'notice' if since > 1.0 and not _clicks(log) else None
    _watch, outcome, _log = _figure_round(rig, after=notice_until_clicked)
    assert outcome['outcome'] == rw.PASSED and outcome['passed_by'] == rw.BY_NOTICE
    assert outcome['clicks'] == 1 and len(_clicks(log)) == 1


def test_a_notice_first_seen_as_the_wait_runs_out_is_closed_not_farmed_under(rig):
    # seen on one look only when the 6 s are up: the pass must wait for the second look and the click
    log = rig[2]

    def notice_at_the_last_moment(since):
        return 'notice' if since > rw.BANNER_WAIT_S - 0.1 and not _clicks(log) else None
    _watch, outcome, _log = _figure_round(rig, after=notice_at_the_last_moment)
    assert outcome['passed_by'] == rw.BY_NOTICE and len(_clicks(log)) == 1

    def notice_as_the_assumed_wait_ends(since):
        return 'notice' if since > rw.ASSUMED_AFTER_S - 0.1 and not _clicks(log) else None
    log.clear()
    _watch, outcome, _log = _figure_round(rig, result=None, after=notice_as_the_assumed_wait_ends)
    assert outcome['passed_by'] == rw.BY_NOTICE and len(_clicks(log)) == 1


def test_a_figure_round_with_no_banner_no_jail_and_no_notice_is_taken_as_passed(rig):
    _watch, outcome, log = _figure_round(rig, result=None)
    assert outcome['outcome'] == rw.PASSED and outcome['passed_by'] == rw.BY_ASSUMED
    assert outcome['solver_result'] is None and log == []
    gone = outcome['window_gone_at_s']
    assert rw.ASSUMED_AFTER_S <= outcome['ended_at_s'] - gone <= rw.ASSUMED_AFTER_S + 1.0


def test_a_failed_figure_round_reaches_the_room_of_truth_before_it_is_taken_as_passed(rig):
    # the slower of the two recorded fails: the Room of Truth 14 s after the window closed
    _watch, outcome, _log = _figure_round(rig, result=None,
                                          after=lambda since: 'jail' if since > 14.0 else None,
                                          is_jail=lambda frame: frame == 'jail')
    assert outcome['outcome'] == rw.JAILED
    assert rw.ASSUMED_AFTER_S > 14.0 + 5.0                  # with room to spare


def test_a_figure_window_that_never_closes_is_not_a_pass_even_with_the_banner(rig):
    _watch, outcome, _log = _figure_round(rig, after=lambda since: 'window')
    assert outcome['outcome'] == rw.NONE and outcome['passed_by'] is None


def test_a_violetta_round_is_never_taken_as_passed_without_its_notice(rig):
    clock, _screen, log = rig
    outcome = rw.RoundWatch('violetta', clock.now, solver=_SolverWith(clock, clock.now + 5.0, None)).run()
    assert outcome['outcome'] == rw.NONE and outcome['passed_by'] is None and log == []


def test_a_solver_whose_result_cannot_be_read_changes_nothing(rig):
    clock, _screen, _log = rig

    class Broken(_Solver):
        def result(self):
            raise RuntimeError('no summary')
    outcome = rw.RoundWatch('violetta', clock.now, solver=Broken(clock, clock.now + 1.0)).run()
    assert outcome['outcome'] == rw.NONE and outcome['solver_result'] is None


def test_the_solver_thread_tells_the_result_only_once_the_solver_has_ended():
    release = threading.Event()

    class Solver:
        summary = {'result': None}

        def run(self):
            release.wait(5)
            self.summary['result'] = 'success'
    thread = rw.SolverThread(Solver())
    thread.start()
    assert thread.result() is None                          # still running
    release.set()
    thread.join(5)
    assert thread.result() == 'success'
    bare = rw.SolverThread(type('S', (), {'run': lambda self: None})())
    bare.start()
    bare.join(5)
    assert bare.result() is None                            # a solver without a summary


def test_a_banner_pass_farms_again_and_the_log_says_how(after, capsys, on_farming_map):
    after.outcome = {'outcome': rw.PASSED, 'clicks': 0, 'passed_by': rw.BY_BANNER}
    after.run(resume=True)
    assert after.events == [('hotkeys during the wait', False), 'siren off', 'ding', 'Enabled']
    assert 'SUCCESS banner' in capsys.readouterr().out
    assert after.written()['passed_by'] == 'banner' and after.written()['resumed'] is True


def test_an_assumed_pass_farms_again_and_the_log_says_it_was_assumed(after, capsys, on_farming_map):
    after.outcome = {'outcome': rw.PASSED, 'clicks': 0, 'passed_by': rw.BY_ASSUMED}
    after.run(resume=True)
    assert 'Enabled' in after.events and 'taken as passed' in capsys.readouterr().out


def test_the_figure_solver_is_started_on_a_thread_that_tells_its_result(monkeypatch, tmp_path):
    nm = importlib.import_module('src.modules.notifier')

    class Solver:
        def __init__(self, log_dir=None, detected_at=None):
            self.summary = {'result': None}

        def run(self):
            self.summary['result'] = 'success'
    monkeypatch.setattr(nm, 'FigureSolver', Solver)
    thread = nm.Notifier._start_solver('figure', str(tmp_path), 0.0)
    thread.join(5)
    assert isinstance(thread, rw.SolverThread) and thread.result() == 'success'
    assert nm.Notifier._start_solver('starburst', str(tmp_path), 0.0) is None


def test_farming_does_not_start_under_a_click_notice(monkeypatch):
    nm = importlib.import_module('src.modules.notifier')
    monkeypatch.setattr(nm, 'find_starburst', lambda frame: object())
    assert 'click notice' in _clear_check(monkeypatch, _scene())[1]
