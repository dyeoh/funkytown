"""After a Lie Detector minigame: wait for the game's verdict and close its pass notice.

Maple 2026-12-09: the Violetta solver answered all four turns, the window
closed and 0.25 s later the game showed "You have successfully passed the Lie
Detector test" with an OK button. Nothing looked for it. The bot stayed
stopped for over an hour and the character died.

RoundWatch runs on the Notifier's thread once a minigame window has shown:

* While the round's solver runs it only sleeps: no image work competes with it.
* Then, every LOOK_EVERY_S: is the minigame window still up, is the pass
  notice there (the captcha flow's finder: the game's OK sprite under the
  "successfully passed" line), and once the window has gone, is this the Room
  of Truth.
* The notice seen on SEEN_LOOKS looks in a row at one place is closed: the
  cursor goes to the OK button, the text line is checked again on the latest
  frame, and only then one click in place. If a human closes the notice while
  the cursor travels, nothing is clicked: something else may be behind it.
* Ends as PASSED (notice seen and gone), JAILED, or NONE (nothing within
  AFTER_WINDOW_S of the window going, or WAIT_S from detection).

A figure round ends differently (Maple 2026-12-10, passed, then stopped for 8
hours): "SUCCESS!" for 0.6 s inside the window, the window closes, and no
notice follows. Both recorded fails showed no banner and were in the Room of
Truth 11 and 14 s after the window closed. So:

* The solver saw the banner (its result is 'success'): PASSED once the window
  has been gone BANNER_WAIT_S without the Room of Truth. A notice showing up
  meanwhile is still closed.
* No banner seen, a family in NO_NOTICE_FAMILIES: PASSED once the window has
  been gone ASSUMED_AFTER_S with neither the Room of Truth nor a notice.

``outcome['passed_by']`` says which: 'notice', 'banner' or 'assumed'.

The Notifier decides what follows (farm again, the jail alert, wait for a human).
"""

import json
import os
import threading
import time

from src.common import config
from src.common.vkeys import mouse_left_click, mouse_move_to
from src.game.lie_detector import find_pass_notice, pass_notice_at
from src.modules.burst_recorder import window_rect

PASSED, JAILED, NONE = 'passed', 'jailed', 'none'
BY_NOTICE, BY_BANNER, BY_ASSUMED = 'notice', 'banner', 'assumed'
SOLVER_SUCCESS = 'success'    # FigureSolver's summary['result'] for the game's own banner
OUTCOME_FILE = 'outcome.json'

LOOK_EVERY_S = 0.25
POLL_S = 0.05                 # the silence key is checked this often, whatever else is waited for
FULL_FRAME_EVERY = 4          # looks: the whole frame now and then, the middle of the screen otherwise
SEEN_LOOKS = 2                # the notice on this many looks in a row before it is touched
SAME_PLACE_PX = 6
AFTER_WINDOW_S = 20.0         # the notice came 0.25 s after the window went (Maple 2026-12-09)
NO_NOTICE_FAMILIES = ('figure',)    # a pass shows no notice box
BANNER_WAIT_S = 6.0           # banner seen: this long after the window for the Room of Truth to win
ASSUMED_AFTER_S = 25.0        # no banner seen: the fails were in the Room of Truth within 14 s
WAIT_S = 120.0                # from detection, whatever happens
SOLVER_WAIT_S = 90.0          # a solver that has not ended by then is no longer waited for
MOUSE_WAIT_S = 5.0            # for a solver that still owns the mouse
CLICKS = 3
CLICK_GAP_S = 1.0             # a slow close must not be clicked twice
SETTLE_S = 0.15               # cursor on the button before the notice is checked again
GONE_LOOKS = 2
GONE_WAIT_S = 2.0
WINDOW_BACK_LOOKS = 2         # the title on one look only (an effect that looks like it) is not the window


class SolverThread(threading.Thread):
    """A round's solver on its own thread; ``result`` is the solver's own verdict once it has ended."""

    def __init__(self, solver):
        super().__init__(target=solver.run, daemon=True)
        self._round_solver = solver

    def result(self):
        """The solver's summary['result'] ('success', 'fail' or None); None while it still runs."""
        if self.is_alive():
            return None
        summary = getattr(self._round_solver, 'summary', None)
        return summary.get('result') if isinstance(summary, dict) else None


class RoundWatch:
    """One minigame round's ending; ``run`` blocks until it is known and returns the outcome."""

    def __init__(self, family, detected_at, solver=None, is_jail=None, on_look=None):
        """SOLVER: the round's solver thread (a SolverThread tells its result), or None.
        IS_JAIL(frame): the Room of Truth check.
        ON_LOOK(): called every POLL_S or so (the Notifier reads the silence key there)."""
        self._family = family
        self._detected_at = detected_at
        self._solver = solver
        self._is_jail = is_jail or (lambda frame: False)
        self._on_look = on_look or (lambda: None)
        self._rect, self._gone_at, self._window_looks = None, None, 0
        self._seen, self._looks = [], 0
        self._banner = False
        self.jail_frame = None
        self.outcome = {'outcome': NONE, 'family': family, 'notice_at_s': None, 'notice_ok': None,
                        'window_gone_at_s': None, 'clicks': 0, 'ended_at_s': None,
                        'solver_result': None, 'passed_by': None}

    def run(self):
        """The outcome dict: 'outcome' is PASSED, JAILED or NONE. Never raises."""
        try:
            self.outcome['outcome'] = self._watch()
        except Exception as e:      # an unknown ending is handled as "nothing seen"
            print(f'[RoundWatch] stopped on error: {e}')
            self.outcome['outcome'] = NONE
            self.outcome['error'] = str(e)
        self.outcome['ended_at_s'] = self._since_detection()
        return self.outcome

    # --- the watch ---------------------------------------------------------------

    def _watch(self):
        self._wait_for_solver()
        self._read_solver_result()
        deadline = self._detected_at + WAIT_S
        while time.perf_counter() < deadline:
            frame = _frame()
            if frame is None:
                self._sleep(POLL_S)
                continue
            verdict = self._look(frame)
            if verdict is None:
                verdict = self._without_a_notice()
            if verdict is not None:
                return verdict
            self._sleep(LOOK_EVERY_S)
        return NONE

    def _wait_for_solver(self):
        """Sleep while the solver runs: it has the CPU and the mouse to itself."""
        deadline = time.perf_counter() + SOLVER_WAIT_S
        while self._solver is not None and self._solver.is_alive() and time.perf_counter() < deadline:
            self._sleep(POLL_S * 2)

    def _read_solver_result(self):
        """Note what the solver made of the round; a solver without a result changes nothing."""
        result = getattr(self._solver, 'result', None)
        try:
            self.outcome['solver_result'] = result() if callable(result) else None
        except Exception as e:
            print(f'[RoundWatch] the solver result could not be read: {e}')
        self._banner = self.outcome['solver_result'] == SOLVER_SUCCESS

    def _without_a_notice(self):
        """The verdict once the window has been gone long enough with no notice and no jail; None before."""
        if self._gone_at is None or self._seen:
            return None                 # a notice seen on one look so far is closed first, not farmed under
        gone_for = time.perf_counter() - self._gone_at
        if self._banner and gone_for > BANNER_WAIT_S:
            return self._passed_by(BY_BANNER)
        no_notice = self._family in NO_NOTICE_FAMILIES
        if gone_for <= (ASSUMED_AFTER_S if no_notice else AFTER_WINDOW_S):
            return None
        return self._passed_by(BY_ASSUMED) if no_notice else NONE

    def _passed_by(self, how):
        self.outcome['passed_by'] = how
        return PASSED

    def _look(self, frame):
        """PASSED / JAILED when this frame settles it, else None."""
        self._looks += 1
        self._rect = window_rect(frame, self._family, self._rect)
        self._note_window(self._rect is not None)
        ok = find_pass_notice(frame, region=self._search_region(frame))
        if self._seen_enough(ok):
            return self._close(ok)
        if self._gone_at is not None and self._is_jail(frame):
            self.jail_frame = frame
            return JAILED
        return None

    def _note_window(self, up):
        """Track when the window went. Once gone it is back only after WINDOW_BACK_LOOKS looks in a row."""
        if not up:
            self._window_looks = 0
            if self._gone_at is None:
                self._gone_at = time.perf_counter()
                self.outcome['window_gone_at_s'] = self._since_detection()
            return
        self._window_looks += 1
        if self._window_looks >= WINDOW_BACK_LOOKS:
            self._gone_at = None

    def _search_region(self, frame):
        """The middle of the screen (the notice is centred), the whole frame every FULL_FRAME_EVERY looks."""
        if self._looks % FULL_FRAME_EVERY == 0:
            return None
        height, width = frame.shape[:2]
        return width // 4, height // 4, 3 * width // 4, 3 * height // 4

    def _seen_enough(self, ok):
        """True once the notice has been at one place on SEEN_LOOKS looks in a row."""
        if ok is None or (self._seen and not _near(ok, self._seen[-1])):
            self._seen = [] if ok is None else [ok]
            return False
        self._seen.append(ok)
        return len(self._seen) >= SEEN_LOOKS

    # --- closing the notice ------------------------------------------------------

    def _close(self, ok):
        """Click OK until the notice has gone: PASSED when it has, NONE when it would not go."""
        self.outcome['notice_at_s'] = self._since_detection()
        self.outcome['notice_ok'] = list(ok)
        print(f'[RoundWatch] {self._family}: the pass notice is up (OK at {ok}) - closing it')
        if not self._take_mouse():
            print('[RoundWatch] the mouse is still in use: the notice is left alone')
            return NONE
        try:
            closed = self._click_until_gone(ok)
        finally:
            config.cursor_owner = None
        if closed:
            return self._passed_by(BY_NOTICE)
        print(f'[RoundWatch] the notice is still up after {self.outcome["clicks"]} click(s)')
        return NONE

    def _take_mouse(self):
        """Own the mouse (config.cursor_owner); False if someone else still has it after MOUSE_WAIT_S."""
        deadline = time.perf_counter() + MOUSE_WAIT_S
        while config.cursor_owner is not None and time.perf_counter() < deadline:
            self._sleep(POLL_S)
        if config.cursor_owner is not None:
            return False
        config.cursor_owner = threading.get_ident()
        return True

    def _click_until_gone(self, ok):
        for _ in range(CLICKS):
            client = _client_origin()           # read each time: the game window may have been moved
            mouse_move_to(client[0] + ok[0], client[1] + ok[1])
            self._sleep(SETTLE_S)
            frame = _frame()
            if frame is None:
                return False                    # nothing to check the click against
            if not pass_notice_at(frame, ok):
                return True                     # gone (a click of ours, or a human): never click blind
            clicked_at = time.perf_counter()
            mouse_left_click(1)
            self.outcome['clicks'] += 1
            if self._gone(ok):
                return True
            self._sleep(max(0.0, CLICK_GAP_S - (time.perf_counter() - clicked_at)))
        return False

    def _gone(self, ok):
        """True once the notice has been absent on GONE_LOOKS looks, within GONE_WAIT_S."""
        deadline = time.perf_counter() + GONE_WAIT_S
        absent = 0
        while time.perf_counter() < deadline:
            self._sleep(POLL_S * 2)
            frame = _frame()
            if frame is None:
                continue
            absent = 0 if pass_notice_at(frame, ok) else absent + 1
            if absent >= GONE_LOOKS:
                return True
        return False

    # --- helpers -----------------------------------------------------------------

    def _sleep(self, seconds):
        """Sleep in POLL_S slices, calling on_look between them."""
        deadline = time.perf_counter() + seconds
        while True:
            self._on_look()
            left = deadline - time.perf_counter()
            if left <= 0:
                return
            time.sleep(min(POLL_S, left))

    def _since_detection(self):
        return round(time.perf_counter() - self._detected_at, 2)


def write_outcome(folder, outcome):
    """outcome.json in the round's folder; a failure only logs."""
    try:
        with open(os.path.join(folder, OUTCOME_FILE), 'w', encoding='utf-8') as f:
            json.dump(outcome, f, indent=1)
    except (OSError, TypeError) as e:
        print(f'[RoundWatch] outcome not written: {e}')


def _frame():
    return config.capture.frame if config.capture is not None else None


def _near(a, b):
    return abs(a[0] - b[0]) <= SAME_PLACE_PX and abs(a[1] - b[1]) <= SAME_PLACE_PX


def _client_origin():
    window = getattr(config.capture, 'window', None) or {}
    return window.get('left', 0) or 0, window.get('top', 0) or 0
