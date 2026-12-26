"""
Notifier Module
================

Monitors the game for dangerous events and takes corrective action:
  - Death detection & revival
  - Black screen recovery (room change, disconnect, server kick)
  - Login screen detection after disconnect
  - Other player detection & auto channel change
  - Rune detection & alerting
  - Max meso handling & character swap scheduling
  - UI cleanup (end chat, unable CC dialogs)
"""

import json
import os
import threading
import time
import traceback
from collections import deque

import cv2
import numpy as np

from src.common import config, debug_shots, thread_priority, utils, vkeys
from src.common.audio_alert import AudioPlayer
from src.common.bot_state import BotState
from src.common.interfaces import Configurable
from src.common.local_settings import local_settings
from src.common.templates import (
    END_CHAT_HASH,
    END_CHAT_TEMPLATE,
    EXPOSED_TEMPLATE,
    MAX_MESO_RED,
    MENU_ICON,
    REVIVE_TEMPLATE,
    UNABLE_CC_HASH,
    UNABLE_CC_TEMPLATE,
    WORLD_MAP_ICON,
    thresholds,
)
from src.common.timing import timing
from src.common.ui_interfaces import CursorSafety
from src.common.vkeys import (click, key_down, key_up, mouse_move_to, mouse_selftest, operational_press,
                              press, release_all_keys)
from src.detection import lie_detector as captcha_panel
from src.detection import lie_detector_variants
from src.detection.figure.choice import KINDS as FIGURE_TRACKERS
from src.detection.lie_detector import CaptchaDetector
from src.detection.lie_detector_variants import VariantDetector
from src.detection.room_of_truth import RoomOfTruthDetector
from src.detection.starburst import StarburstDetector, find_starburst, notice_crop
from src.detection.starburst_text import TEXT_MIN, check_refuses, is_other_text, text_score
from src.detection.meso_cap import MESO_CONFIRM_HITS, MESO_HIT_SCORE, MesoCapDetector, match_banner
from src.game import ardent as ardent_win
from src.game import cash_shop as cash_shop_win
from src.game import location
from src.game.character_swap import character_swap
from src.game.character_swap import _MAX_PRESETS as MAX_PRESETS
from src.game.lie_detector import FAILED, FALSE_ALARM, lie_detector_solver
from src.game.game_guide import game_guide
from src.game.scheduler import dailies
from src.game.storage import storage
from src.modules.burst_recorder import BurstRecorder, convert_leftovers, convert_raw
from src.modules.farm_start import Started, farm_start
from src.modules.figure_solver import FigureSolver, benchmark
from src.modules.round_watch import (BY_ASSUMED, BY_BANNER, JAILED, PASSED, RoundWatch, SolverThread,
                                     write_outcome)
from src.modules.starburst_clicker import StarburstClicker
from src.modules.twilio import notify_number
from src.modules.violetta_solver import ViolettaSolver
from src.routine.components import Point

# A rune's symbol on the minimap
RUNE_RANGES = (
    ((141, 148, 245), (146, 158, 255)),
)
rune_filtered = utils.filter_color(cv2.imread('assets/detection/minimap/rune.png'), RUNE_RANGES)
RUNE_TEMPLATE = cv2.cvtColor(rune_filtered, cv2.COLOR_BGR2GRAY)

# Other players' symbols on the minimap
OTHER_RANGES = (
    ((0, 245, 215), (10, 255, 255)),
)
other_filtered = utils.filter_color(cv2.imread('assets/detection/minimap/other_player.png'), OTHER_RANGES)
OTHER_TEMPLATE = cv2.cvtColor(other_filtered, cv2.COLOR_BGR2GRAY)

# X offset from the "end chat" match to its confirm button, in reference-client
# pixels (1366x768). Scaled to the live client via utils.scale_offset().
_END_CHAT_CONFIRM_X = 350



def get_alert_path(name):
    return os.path.join(Notifier.ALERTS_DIR, f'{name}.mp3')


class Notifier(Configurable):
    DEFAULT_CONFIG = {
        'test': ''
    }
    ALERTS_DIR = os.path.join('assets', 'alerts')

    def __init__(self):
        """Initializes this Notifier object's main thread."""
        super().__init__('notifier')
        config.notifier = self
        self.mixer = AudioPlayer()

        self.ready = False
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

        self.room_change_threshold = 0.9
        self.rune_alert_delay = 360         # 4.5 minutes

        # Per-iteration state (persists across loop iterations)
        self._prev_others = 0
        self._others = 0
        self._rune_start_time = 0
        self._frame_counter = 0
        self._failures = {}                 # check name -> (failures not yet reported, when last reported)
        self._stray_window_misses = 0
        self._meso_rotation_queue = None  # Ordered list of remaining presets to rotate through, or None when idle
        self._captcha_detector = CaptchaDetector()
        self._variant_detector = VariantDetector()
        self._jail_detector = RoomOfTruthDetector()
        self._starburst_detector = StarburstDetector()
        # (loop time, capture time, frame) of the frames this loop saw last
        self._recent_frames = deque(maxlen=self.STARBURST_BEFORE_FRAMES)
        self._meso_detector = MesoCapDetector()

    def start(self):
        """Starts this Notifier's thread."""
        print('\n[~] Started notifier')
        self.thread.start()
        threading.Thread(target=self._startup_housekeeping, daemon=True).start()

    STARTUP_HOUSEKEEPING_DELAY_S = 30.0    # after the bot's own start-up work
    STARTUP_LOGIN_WAIT_S = 900.0           # ...and for the login to be through, at most this long
    STARTUP_POLL_S = 5.0

    def _startup_housekeeping(self):
        """Once per run, at low priority: raw recordings an earlier run left, then the figure trackers' speed here.

        The benchmark line in the log is this machine's baseline: the same
        tracker on the same recorded frames took 33 ms on the host PC and
        180 ms in a live round on the VM (Maple 2026-12-09). It waits for
        the login to be through (a loading game would be what it measured)
        and gives way to a live round.
        """
        thread_priority.set_current(thread_priority.BELOW_NORMAL)
        time.sleep(self.STARTUP_HOUSEKEEPING_DELAY_S)
        deadline = time.perf_counter() + self.STARTUP_LOGIN_WAIT_S
        while self._starting_up() and time.perf_counter() < deadline:
            time.sleep(self.STARTUP_POLL_S)
        state = config.state_manager.state.value if config.state_manager else ''
        figure_benchmarks = [lambda kind=kind: benchmark(state=state, kind=kind) for kind in FIGURE_TRACKERS]
        for step in (lambda: convert_leftovers(debug_shots.MINIGAME_ROOT), *figure_benchmarks):
            try:
                step()
            except Exception as e:
                print(f'[Notifier] start-up housekeeping: {e}')

    @staticmethod
    def _starting_up():
        """True while the client is not up or the login is under way."""
        manager = config.state_manager
        return manager is not None and (manager.is_in_login_flow() or manager.is_pre_login())

    # ==================================================================
    #  Main loop
    # ==================================================================

    looked_at = None      # perf_counter of the watchers' last round: how long they have been held up

    PASS_SLEEP_S = 0.05
    FAILED_PASS_PAUSE_S = 0.5      # after a pass that failed, which may fail again at once
    FAILURE_LOG_EVERY_S = 60.0     # one traceback a minute for each thing that keeps failing

    def _main(self):
        self.ready = True
        self._rune_start_time = time.time()
        threading.Thread(target=mouse_selftest, daemon=True).start()   # waits for the devices
        self._rolled_at = 0.0
        self._jail_checked_at = 0.0

        while True:
            self._guarded_pass()

    def _guarded_pass(self):
        """One pass of the watchers that cannot end their thread.

        An exception in a pass used to end the thread, and from then on nobody
        looked for a Lie Detector, a death or a rune while the bot farmed on.
        """
        self.looked_at = time.perf_counter()
        try:
            rest = self._look_once()
        except Exception:
            self._note_failure('pass')
            time.sleep(self.FAILED_PASS_PAUSE_S)
            return
        if rest:
            time.sleep(self.PASS_SLEEP_S)

    def _look_once(self):
        """One pass. False when the next should follow at once: something was handled."""
        if not config.state_manager.is_active():
            return True
        frame = config.capture.frame
        if frame is None:
            return True

        # Copy frame to avoid race with capture thread
        try:
            frame = frame.copy()
            height, width = frame.shape[:2]
        except Exception:
            return True
        captured_at = getattr(config.capture, 'image_time', None)
        self._recent_frames.append((time.perf_counter(), captured_at, frame))
        self._roll_evidence(frame)
        if self._checked('room_of_truth', self._handle_room_of_truth, frame):
            return False  # stopped: is_active() is now False

        minimap = config.capture.minimap.get('minimap')
        if minimap is None:
            return True

        auto_settings = config.gui.settings.auto

        try:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        except cv2.error:
            return True

        self._frame_counter += 1
        minimap_changed = utils.minimap_changed(minimap)

        # --- Priority checks (every frame) ---
        if self._checked('lie_detector', self._handle_lie_detector, frame):
            return False
        if self._checked('revive', self._handle_revive, frame, gray, height, width):
            return False
        if self._checked('black_screen', self._handle_black_screen, frame):
            return False

        try:
            # --- Scheduled tasks ---
            self._handle_midnight_swap(auto_settings)
            self._handle_max_meso(frame, gray, height, width, auto_settings)

            # --- UI cleanup (periodic) ---
            self._handle_unable_cc(frame, gray, height)
            self._handle_end_chat(frame, gray, height)
            self._handle_stray_windows(frame)

            # --- Player detection & auto CC ---
            self._handle_other_players(minimap, minimap_changed, auto_settings)

            # --- Rune detection ---
            self._handle_rune(minimap, minimap_changed)
        except Exception as e:
            print(f'[Notifier] Error in handler: {e}')
        return True

    def _checked(self, name, handler, *args):
        """HANDLER's answer; False when it raised, so that the checks after it still run."""
        try:
            return handler(*args)
        except Exception:
            self._note_failure(name)
            return False

    def _note_failure(self, name):
        """Print the exception being handled, once a minute for each NAME, with how often it came."""
        now = time.perf_counter()
        count, logged_at = self._failures.get(name, (0, None))
        count += 1
        if logged_at is not None and now - logged_at < self.FAILURE_LOG_EVERY_S:
            self._failures[name] = (count, logged_at)
            return
        self._failures[name] = (0, now)
        print(f'[Notifier] The {name} check failed ({count} time(s) since the last report); the watchers go on:')
        print(traceback.format_exc())

    # ==================================================================
    #  Evidence
    # ==================================================================

    ROLLING_EVERY_S = 5.0
    ROLLING_KEEP = 15   # ~75 s: a missed Lie Detector (60 s on screen) is always in it

    def _roll_evidence(self, frame):
        """Keep one frame every ROLLING_EVERY_S in logs/debug/rolling (frozen on an incident)."""
        now = time.perf_counter()
        if now - self._rolled_at < self.ROLLING_EVERY_S:
            return
        self._rolled_at = now
        try:
            debug_shots.save(debug_shots.ROLLING, 'frame', frame, keep=self.ROLLING_KEEP)
        except Exception as e:
            print(f'[Notifier] Rolling evidence frame not saved: {e}')

    JAIL_CHECK_EVERY_S = 0.5  # by time: runs before the minimap guard, where the frame counter stops

    def _handle_room_of_truth(self, frame):
        """In the Room of Truth: stop all input, alert once, keep the frames that led here."""
        now = time.perf_counter()
        if now - self._jail_checked_at < self.JAIL_CHECK_EVERY_S:
            return False
        self._jail_checked_at = now
        if not self._jail_detector.update(frame):
            return False
        self._stop_jailed(frame)
        return True

    def _stop_jailed(self, frame):
        """In the Room of Truth: stop all input, save the evidence, sound the siren."""
        print("[RoomOfTruth] Jailed (Time Remaining board on a dark map) — bot stopped, no more input")
        config.state_manager.set_state(BotState.IDLE)
        release_all_keys()
        debug_shots.save('room_of_truth', 'jailed', frame)
        _freeze_evidence('room_of_truth')
        self._alert('siren', message='Sent to the ROOM OF TRUTH - the bot has stopped')

    # ==================================================================
    #  Lie Detector captcha
    # ==================================================================

    _LIE_DETECTOR_CHECK_EVERY = 3  # frames (~150 ms): a 60 s countdown, act within ~0.5 s
    _VARIANT_CHECK_EVERY = 10      # frames (~0.5 s): the minigame windows (~30 ms per check)
    VARIANT_RECORD_S = 70.0        # record the screen this long after a minigame window shows
    VARIANT_RECORD_EVERY_S = 1.0
    VARIANT_KEEP = 200
    # Figure tracking: every captured image of the game window, losslessly (burst_recorder),
    # from the moment the window shows to after the round. It used to start 5 s in (standby
    # ~8 s, START at ~10 s on 2026-11-30); on 2026-12-09 play began 8 s after the window and
    # the countdown was missed. Raw while the solver runs (RAW_BURSTS), converted after.
    # Violetta: standby ~15 s, reveal ~4 s, 4 turns of ~8.5 s: ~55 s (bubut specs/violetta.yaml).
    # Every image of the window (lossless), full screen at 10 fps while the window is not found
    # (result screens), for (from, to) seconds after the window first shows.
    BURSTS = {'figure': (0.0, 28.0), 'violetta': (0.0, 60.0)}
    RAW_BURSTS = ('figure',)       # recorded without encoding: nothing may compete with the tracker
    SOLVER_WAIT_S = 45.0           # after the burst: how long the conversion waits for the solver to end
    PRUNE_PAUSE_S = 0.005

    def _handle_lie_variant(self, frame):
        """Violetta / figure-tracking minigame: stop, start its solver, alert, record, wait the round out.

        The frame, the rolling buffer before it (logs/debug/incident) and one frame
        a second for VARIANT_RECORD_S (logs/debug/lie_variant) show which minigame
        it was and how it went.
        """
        if self._frame_counter % self._VARIANT_CHECK_EVERY != 0:
            return False
        family = self._variant_detector.update(frame)
        if family is None:
            return False
        self._on_variant(family, frame)
        return True

    def _on_variant(self, family, frame, resume=None):
        """A minigame window is up: stop, start its solver and the recorder, keep the evidence, alert.

        The solver first. On Maple (2026-12-09) the evidence and the pruning
        of old rounds ran before it, for 2.7 s, and the lock on the still
        shape then came a second before play began.

        Then this thread waits the round out (_after_variant): a pass notice
        is closed and, if RESUME, farming goes on. RESUME None: whether the
        bot is farming now (the notice path stops it earlier and passes its own).
        """
        detected_at = time.perf_counter()
        score = self._variant_detector.last[0]
        if resume is None:
            resume = config.state_manager.state == BotState.ENABLED
        print(f"[LieDetector] {family} minigame window (score={score:.2f}) — stopping, "
              "starting its solver and recording the screen")
        config.state_manager.set_state(BotState.IDLE)
        release_all_keys()
        session = self._variant_folder(family)                  # this round's frames and solver logs
        solver = self._solver_or_none(family, session, detected_at)
        threading.Thread(target=self._record_variant, args=(family, session, solver), daemon=True).start()
        threading.Thread(target=self._keep_variant_evidence, args=(family, session, frame),
                         daemon=True).start()
        # Not _alert: it holds this thread until Start/stop is pressed, and nothing would see the
        # pass notice (Maple 2026-12-09: passed, then stopped for over an hour behind it).
        self._sound_siren(f'LIE DETECTOR {family} minigame on screen - answer it now!')
        self._after_variant(family, session, solver, resume, detected_at)

    def _after_variant(self, family, session, solver, resume, detected_at):
        """Wait the round out: close the pass notice and farm again, or stop for the jail, or call a human.

        Runs on the Notifier's own thread, so its checks (death, rune, the next
        Lie Detector) start again the moment farming does. The hotkeys are off
        meanwhile, as in _alert: Start/stop only silences the siren.
        """
        config.listener.enabled = False
        silenced = []

        def hush_on_key():
            if not silenced and self._stop_key_down():
                silenced.append(time.perf_counter())
                self._quiet()

        try:
            watch = RoundWatch(family, detected_at, solver=solver, is_jail=self._jail_detector.update,
                               on_look=hush_on_key)
            outcome = watch.run()
            kind = outcome['outcome']
            held_by = self._not_clear_to_farm() if kind == PASSED else None
            outcome.update(resume_wanted=bool(resume), held_by=held_by,
                           resumed=kind == PASSED and bool(resume) and held_by is None,
                           silenced_by_key=bool(silenced))
            write_outcome(session, outcome)
            self._act_on_round(family, outcome, watch.jail_frame)
        except Exception as e:      # this is the Notifier's own thread: it must outlive a failed round
            print(f'[LieDetector] {family}: the end of the round was not handled: {e}')
        finally:
            if silenced:        # the press that silenced the siren must not also toggle the bot
                time.sleep(max(0.0, self.KEY_SETTLE_S - (time.perf_counter() - silenced[0])))
            config.listener.enabled = True

    KEY_SETTLE_S = 2.0

    def _act_on_round(self, family, outcome, jail_frame):
        """What follows a round's OUTCOME: farm again, the jail alert, or the wait for a human."""
        kind = outcome['outcome']
        if kind == JAILED:
            self._quiet()
            self._stop_jailed(jail_frame)
            return
        passed = self._pass_words(outcome)
        if kind == PASSED and outcome['resumed']:
            self._quiet()
            self._ding()
            print(f"[LieDetector] {family}: {passed} — farming again")
            self.farm_again('LieDetector')
            return
        if kind == PASSED and outcome['held_by'] is None:
            self._quiet()
            self._ding()
            print(f"[LieDetector] {family}: {passed}; the bot was not farming before")
            return
        if kind == PASSED:
            print(f"[LieDetector] {family}: {passed}, but not farming again: {outcome['held_by']}")
        else:
            print(f"[LieDetector] {family}: no pass notice and no jail seen — waiting for a human")
        if outcome['silenced_by_key']:
            return                                  # a human already answered the siren
        self._wait_for_stop_key()

    @staticmethod
    def _pass_words(outcome):
        """How the round's pass was decided, for the log."""
        how = outcome.get('passed_by')
        if how == BY_BANNER:
            return "passed (the game's SUCCESS banner; no notice followed)"
        if how == BY_ASSUMED:
            return "taken as passed (the window closed, then no Room of Truth and no notice)"
        return f"passed, the notice is closed ({outcome.get('clicks', 0)} click(s))"

    ROUND_CLEAR_SCORES = (lie_detector_variants.THRESHOLD, captcha_panel.MATCH_THRESHOLD)

    def _not_clear_to_farm(self):
        """Why farming must not start again after a passed round, or None when it may."""
        if config.state_manager.state != BotState.IDLE:
            return f'the bot is {config.state_manager.state.value}, not idle'
        if config.cursor_owner is not None:
            return 'the mouse is in use'
        frame = config.capture.frame if config.capture is not None else None
        if frame is None:
            return 'no picture of the game'
        variant_min, panel_min = self.ROUND_CLEAR_SCORES
        try:
            if lie_detector_variants.find_variant(frame)[0] >= variant_min:
                return 'a minigame window is on screen'
            if captcha_panel.find_panel(frame)[0] >= panel_min:
                return 'a captcha panel is on screen'
            if find_starburst(frame) is not None:
                return 'a Lie Detector click notice is on screen'
        except Exception as e:
            return f'the screen could not be checked ({e})'
        return None

    @staticmethod
    def _stop_key_down():
        try:
            return bool(vkeys.is_pressed(config.listener.config['Start/stop']))
        except Exception:
            return False

    def _quiet(self):
        """Stop the siren; a sound device that fails changes nothing else."""
        try:
            self.mixer.stop()
        except Exception as e:
            print(f'[Notifier] Siren not stopped: {e}')

    def _ding(self):
        try:
            self._ping('ding')
        except Exception as e:
            print(f'[Notifier] Ding not played: {e}')

    VARIANT_CATEGORY = 'lie_variant'

    def _variant_folder(self, family):
        """This round's folder, made at once (old rounds are pruned later); the debug folder failing that."""
        try:
            return debug_shots.new_minigame_session(family, prune=False)
        except OSError as e:
            print(f'[LieDetector] no round folder ({e}): logging to the debug folder')
            return os.path.join(debug_shots.DEBUG_ROOT, self.VARIANT_CATEGORY)

    def _solver_or_none(self, family, session, detected_at):
        """FAMILY's solver thread; None when it cannot start, so the round is still recorded and announced.

        A solver that cannot be made (its network is missing, or is not the file
        assets/models.toml describes) raised out of _on_variant before the siren:
        the round went unanswered, unrecorded and unannounced.
        """
        try:
            return self._start_solver(family, session, detected_at)
        except Exception as e:      # the siren must sound whatever the solver did
            print(f'[LieDetector] {family}: its solver could not start ({e}) — a human must answer this round')
            return None

    @staticmethod
    def _start_solver(family, session, detected_at):
        """Start FAMILY's solver on its own thread; the thread, or None for a family without one.

        The thread can tell the solver's own result once it has ended (the figure
        round's SUCCESS banner is the only sign of its pass).
        """
        if family == FIGURE_FAMILY:
            # best effort while real rounds are logged to improve it
            solver = FigureSolver(log_dir=session, detected_at=detected_at)
        elif family == VIOLETTA_FAMILY:
            # answers each turn from the tracker; never clicks without a start slot
            solver = ViolettaSolver(log_dir=session)
        else:
            return None
        thread = SolverThread(solver)
        thread.start()
        return thread

    def _keep_variant_evidence(self, family, session, frame):
        """The detection frame and the rolling frames before it, written at low priority beside the solver."""
        thread_priority.set_current(thread_priority.BELOW_NORMAL)
        label = f'{family}_detected'
        steps = (
            lambda: debug_shots.save(self.VARIANT_CATEGORY, label, frame, keep=self.VARIANT_KEEP),
            lambda: _freeze_evidence(f'lie_{family}'),
            lambda: cv2.imwrite(os.path.join(session, 'detected.png'), frame),
        )
        for step in steps:
            try:
                step()
            except Exception as e:      # evidence: never worth more than a log line
                print(f'[LieDetector] {family} evidence not saved: {e}')

    def _finish_raw_burst(self, session, solver):
        """After a raw burst, at low priority: once the solver has ended, write its images, prune rounds."""
        thread_priority.set_current(thread_priority.BELOW_NORMAL)
        if solver is not None:
            solver.join(timeout=self.SOLVER_WAIT_S)
        try:
            written = convert_raw(session, keep_going=lambda: solver is None or not solver.is_alive())
            print(f"[LieDetector] {written} recorded image(s) written to {session}")
            debug_shots.prune_minigames(pause_s=self.PRUNE_PAUSE_S, spare=os.path.basename(session))
        except Exception as e:
            print(f'[LieDetector] recorded images not written: {e}')

    def _record_variant(self, family, session, solver=None):
        """One frame per VARIANT_RECORD_EVERY_S for VARIANT_RECORD_S (runs while the bot is stopped).

        For the families in BURSTS the game is recorded at the full capture rate as
        well, into this round's SESSION folder (logs/minigames/<time>_<family>:
        lossless window crops, the whole screen at 10 fps while the window is not
        found, frames.jsonl).

        SOLVER: the round's solver thread. While it runs nothing is encoded:
        a RAW_BURSTS family is recorded raw and written out after it, and
        the one-a-second frames wait.
        """
        started = time.perf_counter()
        n, burst = 0, None
        raw = family in self.RAW_BURSTS
        while time.perf_counter() < started + self.VARIANT_RECORD_S:
            elapsed = time.perf_counter() - started
            window = self.BURSTS.get(family)
            if window is not None and burst is None and elapsed >= window[0]:
                burst = BurstRecorder(root=session)
                burst.run(family, until=started + window[1], raw=raw)
                if raw:
                    threading.Thread(target=self._finish_raw_burst, args=(session, solver),
                                     daemon=True).start()
                continue
            if solver is not None and solver.is_alive():
                time.sleep(self.VARIANT_RECORD_EVERY_S)
                continue
            frame = config.capture.frame
            if frame is not None:
                n += 1
                debug_shots.save(self.VARIANT_CATEGORY, f'{family}_{n:03d}', frame, keep=self.VARIANT_KEEP)
            time.sleep(self.VARIANT_RECORD_EVERY_S)
        detail = ''
        if burst:
            detail = (f' and {burst.saved} full-rate ({burst.dropped} dropped, '
                      f"{getattr(burst, 'repeats', 0)} repeats skipped) to {session}")
        print(f"[LieDetector] {family}: recorded {n} frames to logs/debug/{self.VARIANT_CATEGORY}{detail}")

    def _handle_lie_detector(self, frame):
        """Stop everything and answer the Lie Detector captcha when it appears.

        Unanswered within 60 s it sends the character to the Room of Truth and
        flags the account, so input stops at once (keys released, bot paused).
        The solver reads the animated strip, types the answer and records the
        whole appearance to logs/captcha/. Passed: farming resumes. Otherwise
        the siren + SMS give a human the remaining time.
        """
        if self._handle_lie_variant(frame):
            return True
        if self._frame_counter % self._LIE_DETECTOR_CHECK_EVERY != 0:
            return False
        if self._handle_starburst(frame):
            return True
        if not self._captcha_detector.update(frame):
            return False
        print(f"[LieDetector] Captcha detected (score={self._captcha_detector.last_score:.2f}) "
              "— stopping the bot and solving")
        self._answer_captcha(frame, resume=config.state_manager.state == BotState.ENABLED)
        return True

    def _answer_captcha(self, frame, resume):
        """Stop, solve the captcha (or record for a human); farm again afterwards if RESUME."""
        config.state_manager.set_state(BotState.IDLE)
        release_all_keys()
        outcome = lie_detector_solver.solve(frame, self._captcha_detector.last_loc)
        if outcome == FAILED:
            _freeze_evidence('lie_detector_failed')
            # Records while a human answers; farming resumes if they pass it
            # (Maple2 2026-11-30 sat idle for 5 h after a human answer).
            on_passed = self._resume_after_human_answer if resume else None
            lie_detector_solver.record_until_gone(self._captcha_detector.last_loc, on_passed=on_passed)
            self._alert('siren', message='LIE DETECTOR captcha on screen - answer within 60 s!')
            return
        if outcome == FALSE_ALARM:
            print("[LieDetector] False alarm (gone before a reading) — resuming")
        else:
            self._ping('ding')
        if resume:
            self.farm_again('LieDetector')

    # ------------------------------------------------------------------
    #  The "Click N times" starburst notice (before the Lie Detector itself)
    # ------------------------------------------------------------------

    STARBURST_CATEGORY = 'starburst'
    STARBURST_RECORD_S = 75.0      # the notice's 60 s and what opens after it
    STARBURST_RECORD_EVERY_S = 0.1
    STARBURST_FOLLOW_S = 15.0      # after it goes: watch this long for what comes next
    STARBURST_FOLLOW_POLL_S = 0.05
    STARBURST_BEFORE_FRAMES = 10   # frames this loop saw just before the notice (~0.5 s), kept with it
    NOTICE_BACK_FRAMES = 2         # new frames in a row with the notice before it counts as back
    NEAR_MISS_CATEGORY = 'starburst_near'
    OTHER_TEXT_CATEGORY = 'starburst_other_text'   # confirmed sightings the text check took for other text
    NEAR_MISS_MIN = 0.48           # a match this good that is not a confirmed notice: keep a crop of it
    NEAR_MISS_TILTED_MIN = 0.45    # ...and of a turned match this good (frames without a notice: <= 0.49)
    STARBURST_PARK = 'top_left'    # where the cursor goes once the clicks are done
    NEAR_MISS_EVERY_S = 2.0
    NEAR_MISS_KEEP = 50
    CAPTCHA, VARIANT, JAIL, NOTICE_BACK = 'captcha', 'variant', 'jail', 'notice'   # what followed the clicks
    _near_miss_at = float('-inf')
    _other_text_at = float('-inf')

    def _handle_starburst(self, frame):
        """The moving "Click N times" notice: stop, own the mouse, click it, then hand over.

        Runs on this thread like the captcha solver: the notifier only checks
        while the bot runs, so it also watches for what the clicks open. All
        of one notice is kept in its own round folder (logs/minigames/<time>_starburst).
        """
        if not self._starburst_detector.update(frame):
            self._keep_near_miss(frame)
            return False
        if self._menu_not_notice(frame):
            return True
        found = self._starburst_detector.last
        text = text_score(frame, found)
        if self._other_text(frame, found, text):
            return False
        resume = config.state_manager.state == BotState.ENABLED
        print(f"[Starburst] Lie Detector notice (score={found.score:.2f}, tilt={found.angle:+.0f}, "
              f"text={_signed(text)}) at {found.centre} — stopping the bot and clicking it")
        config.state_manager.set_state(BotState.IDLE)
        release_all_keys()
        detection = {'detected_at': time.perf_counter(), 'score': round(found.score, 3),
                     'box': list(found.box), 'angle': found.angle, 'resume': resume,
                     'text': None if text is None else round(text, 3)}
        stop_recording = threading.Event()
        config.cursor_owner = threading.get_ident()   # nothing else moves the mouse meanwhile
        try:
            # Not _alert: it waits for the Start/stop key, and the clicks below would never happen
            # (Maple 2026-12-08: the notice ran out its 60 s unclicked behind the siren).
            self._sound_siren('LIE DETECTOR notice: click the moving blob until it goes!')
            session = self._starburst_folder()
            # the evidence is written by another thread: a slow or full disk never holds up the clicks
            threading.Thread(target=_save_notice_evidence, daemon=True,
                             args=(session, frame, list(self._recent_frames), detection)).start()
            self._record_starburst(session, stop_recording)
            opened = self._click_starburst(StarburstClicker(
                log_dir=session, tilt=found.angle, seen=found, interrupted=self._something_opened))
        finally:
            config.cursor_owner = None
            self.mixer.stop()   # whatever the clicks opened raises its own alert
        self._after_starburst(opened, resume, stop_recording)
        return True

    def _menu_not_notice(self, frame):
        """True when what the notice check confirmed is the game MENU: closed here, nothing else done.

        The MENU (a stray ESC opens it) has rows of text at the notice's
        line pitch and scores 0.57-0.60 where real notices start at 0.60:
        four false alarms on Maple, 2026-12-08, each with the bot stopped,
        the siren and a click on a menu entry. Its header is unmistakable
        (0.98+ on those four, under 0.50 on real notices). A notice behind
        the menu is confirmed again on the next checks, the menu gone.
        """
        from src.game.login_popups import login_popups
        try:
            closed = login_popups.close_menu(frame)
        except Exception as e:   # a failing check must never keep a real notice from being clicked
            print(f"[Starburst] menu check failed ({e}): taking it for the notice")
            closed = False
        if not closed:
            return False
        print("[Starburst] that is the game MENU, not the notice — closed it, farming on")
        self._starburst_detector.reset()
        return True

    def _other_text(self, frame, found, text):
        """True when the confirmed sighting is to be ignored: its text is not the notice's (starburst_text).

        Only with the setting lie_detector.text_check; without it the score
        is recorded and the sighting is taken for the notice as before. A
        crop is kept either way, at most one every NEAR_MISS_EVERY_S.
        """
        if not is_other_text(text):
            return False
        refuse = check_refuses()
        now = time.perf_counter()
        if now - self._other_text_at >= self.NEAR_MISS_EVERY_S:
            self._other_text_at = now
            does = 'ignored' if refuse else 'the check only records: taken for the notice'
            print(f"[Starburst] the text there is not the notice's (text={text:+.2f}, under {TEXT_MIN}; "
                  f"score={found.score:.2f} at {found.centre}) — {does}")
            self._keep_crop(self.OTHER_TEXT_CATEGORY, frame, found, text)
        if refuse:
            self._starburst_detector.reset()
        return refuse

    def _keep_crop(self, category, frame, found, text):
        """A lossless crop of the sighting FOUND in the debug folder CATEGORY; the name carries scores and place."""
        label = f'score{round(found.score * 100):03d}_x{found.centre[0]:04d}_y{found.centre[1]:04d}'
        if found.angle:
            label += f'_tilt{round(found.angle):+03d}'
        if text is not None:
            label += f'_text{round(text * 100):+04d}'
        try:
            debug_shots.save(category, label, notice_crop(frame, found.box)[0], keep=self.NEAR_MISS_KEEP, quiet=True)
        except Exception as e:
            print(f'[Starburst] {category} crop not saved: {e}')

    def _starburst_folder(self):
        """This notice's round folder; the shared debug folder if it cannot be made (the clicks go on)."""
        try:
            return debug_shots.new_minigame_session('starburst')
        except OSError as e:
            print(f'[Starburst] no round folder ({e}): logging to the debug folder')
            return os.path.join(debug_shots.DEBUG_ROOT, self.STARBURST_CATEGORY)

    def _click_starburst(self, clicker):
        """Click the notice until it stays gone; returns what followed (see _watch_after_starburst).

        A notice that was only hidden (damage numbers over its text) comes
        back while we watch for what opened: then it is clicked again.
        """
        while True:
            self._opened_while_clicking = None
            summary = clicker.run()
            print(f"[Starburst] {summary['clicks']} click(s), {summary.get('registered', 0)} counted, "
                  f"{summary['stopped']}")
            self._park_cursor()
            if summary['stopped'] == 'opened' and self._opened_while_clicking is not None:
                return self._opened_while_clicking
            opened = self._watch_after_starburst(may_return=summary['stopped'] == 'gone')
            if opened[0] != self.NOTICE_BACK:
                return opened
            print("[Starburst] the notice is back — clicking again")

    def _park_cursor(self):
        """Take the cursor off the notice's last spot.

        The captcha opened with its strip right under the last click and
        the cursor's hand hid a letter of it (Maple 2026-12-09). Called
        while this thread owns the mouse.
        """
        try:
            x, y = CursorSafety.get_safe_position(self.STARBURST_PARK)
            mouse_move_to(x, y)
        except Exception as e:   # not worth losing the hand-over for
            print(f"[Starburst] cursor not parked: {e}")

    def _record_starburst(self, session, stop):
        """The whole screen at 10 fps (JPEG) into SESSION until STOP is set, at most STARBURST_RECORD_S."""
        until = time.perf_counter() + self.STARBURST_RECORD_S
        recorder = BurstRecorder(root=session)
        threading.Thread(target=recorder.run, args=('starburst', until),
                         kwargs={'full_frame': True, 'every_s': self.STARBURST_RECORD_EVERY_S, 'stop': stop},
                         daemon=True).start()

    def _what_opened(self, frame):
        """(kind, FRAME, minigame family) when FRAME shows a captcha, a minigame or the jail, else None."""
        if self._captcha_detector.update(frame):
            return self.CAPTCHA, frame, None
        family = self._variant_detector.update(frame)
        if family is not None:
            return self.VARIANT, frame, family
        if self._jail_detector.update(frame):
            return self.JAIL, frame, None
        return None

    def _something_opened(self, frame):
        """For the clicker, on frames without the notice: True when something has opened.

        What opened is kept for the hand-over.
        """
        opened = self._what_opened(frame)
        if opened is None:
            return False
        self._opened_while_clicking = opened
        return True

    def _watch_after_starburst(self, may_return):
        """What the clicks opened within STARBURST_FOLLOW_S: (kind, frame, minigame family).

        kind: CAPTCHA, VARIANT, JAIL, NOTICE_BACK (only if MAY_RETURN: the
        notice is on screen again), or None when nothing showed.
        """
        deadline = time.perf_counter() + self.STARBURST_FOLLOW_S
        last, sightings = None, 0
        while time.perf_counter() < deadline:
            frame = config.capture.frame if config.capture is not None else None
            if frame is None or frame is last:
                time.sleep(self.STARBURST_FOLLOW_POLL_S)
                continue
            last = frame
            opened = self._what_opened(frame)
            if opened is not None:
                return opened
            sightings = sightings + 1 if may_return and self._starburst_detector.update(frame) else 0
            if sightings >= self.NOTICE_BACK_FRAMES:   # not on one frame: a window opening can look like it
                return self.NOTICE_BACK, frame, None
        return None, None, None

    def _after_starburst(self, opened, resume, stop_recording):
        """Hand over to whatever the clicks opened: captcha, minigame, jail; else farm again.

        Each of those records itself, so the notice's full-screen recording
        stops there (it would only take CPU from the figure tracker). When
        nothing opened it runs on: that is the case least understood.
        """
        kind, frame, family = opened
        if kind is not None:
            stop_recording.set()
        if kind == self.CAPTCHA:
            print("[Starburst] the captcha opened — answering it")
            self._answer_captcha(frame, resume)
            return
        if kind == self.VARIANT:
            self._on_variant(family, frame, resume=resume)
            return
        if kind == self.JAIL:
            self._stop_jailed(frame)
            return
        frame = config.capture.frame if config.capture is not None else None
        if frame is not None and is_black_screen(frame, threshold=self.room_change_threshold):
            # a map change under way (into the jail?): wait it out, checking for the jail
            jailed = []
            wait_black_screen(timeout=30, abort=lambda: self._jail_seen(jailed))
            if jailed:
                stop_recording.set()
                self._stop_jailed(jailed[0])
                return
        print(f"[Starburst] nothing opened within {self.STARBURST_FOLLOW_S:.0f} s"
              + (" — farming again" if resume else ""))
        if resume:
            self.farm_again('Starburst')

    def _keep_near_miss(self, frame):
        """A crop of a match close under the threshold: a notice the detector nearly missed, or what fools it.

        At most one every NEAR_MISS_EVERY_S, the newest NEAR_MISS_KEEP kept
        (logs/debug/starburst_near; the name carries score, position and what
        the text check makes of it).
        """
        best = self._near_miss()
        if best is None:
            return
        now = time.perf_counter()
        if now - self._near_miss_at < self.NEAR_MISS_EVERY_S:
            return
        self._near_miss_at = now
        self._keep_crop(self.NEAR_MISS_CATEGORY, frame, best, text_score(frame, best))

    def _near_miss(self):
        """The latest check's upright match if it is a near miss, else its turned match if that is one."""
        upright = self._starburst_detector.best
        if upright is not None and upright.score >= self.NEAR_MISS_MIN:
            return upright
        tilted = getattr(self._starburst_detector, 'best_tilted', None)
        if tilted is not None and tilted.score >= self.NEAR_MISS_TILTED_MIN:
            return tilted
        return None

    def _jail_seen(self, found):
        """True (and the frame appended to FOUND) when the current frame shows the Room of Truth."""
        current = config.capture.frame if config.capture is not None else None
        if current is not None and self._jail_detector.update(current):
            found.append(current)
            return True
        return False

    def _resume_after_human_answer(self):
        """A human passed the Lie Detector: resume farming unless someone changed the state meanwhile."""
        if config.state_manager.state != BotState.IDLE:
            return
        print("[LieDetector] Passed by a human — resuming")
        self.farm_again('LieDetector')

    # ==================================================================
    #  Death & revival
    # ==================================================================

    def _handle_revive(self, frame, gray, height, width):
        """Detect death and perform revival sequence. Returns True to skip remaining checks."""
        center_region = (height // 4, 3 * height // 4, width // 4, 3 * width // 4)

        # Template match directly on center ROI (~0.3-0.5ms).
        # No hash pre-screen — death detection is safety-critical and must not
        # produce false negatives due to background-dependent dHash variance
        # (e.g. Ardentmill vs normal map backgrounds).
        revive = utils.multi_match_roi(frame, REVIVE_TEMPLATE, center_region,
                                       threshold=thresholds.REVIVE, gray=gray)
        if len(revive) == 0:
            return False

        print("[Revive] Death detected. Attempting to revive.")
        config.state_manager.set_state(BotState.REVIVING)
        release_all_keys()
        ardent_win.ensure_closed()

        # Press interact until revive template disappears
        while len(revive) > 0:
            release_all_keys()
            time.sleep(0.1)
            key_down(config.bot.config['Interact'])
            time.sleep(1.3)
            key_up(config.bot.config['Interact'])
            time.sleep(0.2)
            revive = utils.multi_match(config.capture.frame, REVIVE_TEMPLATE,
                                       threshold=thresholds.REVIVE)

        print("[Revive] Revive template cleared. Waiting for map to load...")
        here = location.wait_loaded()
        if here is not location.Location.LOADING:
            self._dismiss_stray_after_revive()
        time.sleep(1)
        config.bot.rune_active = False

        # Reset ardent timer so it doesn't immediately trigger after revival
        if config.ardent:
            config.ardent.reset_timer()

        self.farm_again('Revive', here)
        return True

    # ==================================================================
    #  Black screen recovery
    # ==================================================================

    def _handle_black_screen(self, frame):
        """Handle unexpected black screens (room change, disconnect, etc).

        Returns True to skip remaining checks.
        """
        if not config.state_manager.should_check_black_screen():
            return False
        if not is_black_screen(frame, threshold=self.room_change_threshold):
            return False

        print("[BlackScreen] Detected.")
        jailed = []
        for _ in range(self._BLACK_SCREEN_WAITS):
            if wait_black_screen(timeout=30, abort=lambda: self._jail_seen(jailed) or self._game_gone()):
                print("[BlackScreen] Ended.")
                break
            if self._game_gone():
                print("[BlackScreen] The game has closed: the restart takes over")
                return True
            if jailed:
                self._stop_jailed(jailed[0])
                return True
            print("[BlackScreen] Still black, waiting on")

        # Check if still in game (world map icon = in-game UI present)
        time.sleep(0.5)
        in_game = self._check_in_game()

        if in_game:
            self._handle_in_game_recovery()
        else:
            # Not in game — check for server disconnect / login screen
            self._handle_possible_disconnect()

        return True

    _BLACK_SCREEN_WAITS = 10     # x 30 s: then it is no loading screen, look for a disconnect

    def farm_again(self, label: str, here=None) -> bool:
        """Farm on where the character is (farm_start checks where). True if the bot farms.

        HERE: the location, if the caller has just looked. A loading screen is
        waited out as long as an unexpected black screen is.
        """
        for _ in range(self._BLACK_SCREEN_WAITS):
            result = farm_start.start_farming(label, here)
            if result is not Started.LOADING:
                return result is Started.YES
            here = None
        self._handle_possible_disconnect()
        return False

    def relogin_if_disconnected(self) -> bool:
        """One look for the disconnect dialog and the login screen; True if the login was started."""
        from src.login.login_screen import login_screen

        if login_screen.detect_disconnected_dialog():
            login_screen.dismiss_disconnected_dialog()
        if not login_screen.is_active(use_cache=False):
            return False
        print("[Notifier] Login screen detected: the server disconnected. Logging in again...")
        config.state_manager.set_state(BotState.LOGIN)
        from src.modules.listener import Listener
        threading.Thread(target=Listener.start_login, daemon=True).start()
        return True

    @staticmethod
    def _game_gone() -> bool:
        """True once the client has closed or the login has started: nothing in the game is left to watch."""
        return config.state_manager.is_pre_login() or config.state_manager.is_in_login_flow()

    def _check_in_game(self):
        """Check if we're still in the game (world map icon visible)."""
        world_map_icon = utils.multi_match(config.capture.frame, WORLD_MAP_ICON, threshold=0.8)
        return len(world_map_icon) > 0

    def _handle_in_game_recovery(self):
        """Handle recovery when still in-game after black screen (town warp, room change)."""
        from src.game.town_menu import town_menu

        # Check if sent back to town
        in_town = False
        for _ in range(3):
            time.sleep(0.6)
            in_town = town_menu.is_in_town()
            if in_town:
                break
            time.sleep(0.6)

        if in_town:
            print("[BlackScreen] Sent back to town! Checking for exposed message")
            time.sleep(10)
            MAX_EXPOSED_RETRIES = 5
            EXPOSED_CHECK_INTERVAL = 3
            for attempt in range(1, MAX_EXPOSED_RETRIES + 1):
                exposed = utils.multi_match(config.capture.frame, EXPOSED_TEMPLATE, threshold=0.8)
                if len(exposed) > 0:
                    print(f"[BlackScreen] Exposed dialog detected on attempt {attempt}, dismissing")
                    operational_press('enter', 1, down_time=0.5)
                    time.sleep(2)
                    break
                print(f"[BlackScreen] Exposed check attempt {attempt}/{MAX_EXPOSED_RETRIES} — not found")
                time.sleep(EXPOSED_CHECK_INTERVAL)

        # Map changed (portal, town warp): travel back via the world map
        print("[BlackScreen] Map changed — returning to the farming bookmark...")
        self.mixer.stop()
        config.state_manager.set_state(BotState.IDLE)
        # A held attack (e.g. Wild Hunter's hold-down skill) swallows the ESC
        # that opens the game MENU, so let go of everything first.
        release_all_keys()
        time.sleep(2)
        config.listener.enabled = True
        farm_start.resume_farming('BlackScreen')

    def warn_travel_failed(self, label: str, again_in_min: int):
        """One siren and one SMS without waiting for a key: the trip is tried again in AGAIN_IN_MIN minutes."""
        message = f'{label}: could not reach the farming map, trying again every {again_in_min} min'
        print(f'[{label}] {message}')
        try:
            self._ping('siren', volume=0.75)
        except Exception as e:
            print(f'[Notifier] Siren not started: {e}')
        threading.Thread(target=notify_number, args=(message,), daemon=True).start()

    def alert_travel_failed(self, label: str):
        """The siren until the start/stop key: the trips are given up and the bot stays idle."""
        self._alert('siren', message=f'{label}: could not reach the farming map, the bot has stopped')

    def _handle_possible_disconnect(self):
        """
        Handle case where we're NOT in game after black screen.

        Checks for disconnected dialog first (dismiss with ESC), then
        checks for the login screen. Both detect_disconnected_dialog()
        and is_active() move the cursor to a safe position internally
        before template detection.
        """
        print("[BlackScreen] Not in game — checking for server disconnect...")
        time.sleep(1)

        for attempt in range(2):
            if attempt > 0:
                time.sleep(2)

            if self.relogin_if_disconnected():
                return

        # Neither in-game nor at login — unknown state
        print("[BlackScreen] Unknown state after black screen — alerting")
        self._alert('siren')

    # ==================================================================
    #  Scheduled tasks
    # ==================================================================

    def _handle_midnight_swap(self, auto_settings):
        """Check if midnight character swap is needed."""
        if not auto_settings.check_swap_to_first():
            return

        config.state_manager.set_state(BotState.IDLE)
        print("[MidnightSwap] Swapping to first character at midnight")
        time.sleep(0.3)
        release_all_keys()

        if not self.travel_to_town('MidnightSwap'):
            return

        # No "store meso" before swapping: since v255 meso is shared by every
        # character on the account, so it no longer has to be parked in storage.
        steps = [
            (cash_shop_win.store_pets, 'Store pets'),
            (character_swap.swap_to_first, 'Swap to preset 1'),
            (cash_shop_win.retrieve_pets, 'Retrieve pets'),
            (dailies.start_dailies, 'Start dailies'),
        ]

        for fn, desc in steps:
            if not self._safe_step(fn, desc, 'MidnightSwap'):
                return

        self._resume_farming('MidnightSwap')

        # New day — clear meso cap and rotation tracking so potions resume
        if hasattr(config, 'consumables'):
            config.consumables.reset_cap()
        self._meso_rotation_queue = None

    def _build_rotation_queue(self, start: int | None) -> list[int]:
        """Build the ordered list of other configured presets to rotate through.

        Walks presets in round-robin order starting right after START (same
        ordering `character_swap.swap_character` uses), collecting every
        preset that is configured in local settings and isn't START itself.
        If START is None (no active preset), every configured preset is
        included.
        """
        queue = []
        for offset in range(1, MAX_PRESETS + 1):
            if start is None:
                i = offset
            else:
                i = ((start - 1 + offset) % MAX_PRESETS) + 1
            if i == start:
                continue
            if local_settings.get_preset(i):
                queue.append(i)
        return queue

    def _handle_max_meso(self, frame, gray, height, width, auto_settings):
        """Check for max meso and handle character swap if configured.

        Rotation tracking: on first cap detection, builds an ordered queue of
        the other configured presets (round-robin from the starting preset).
        Each cap event pops the next preset off the queue and swaps to it.
        The rotation is complete once the queue is empty — an unambiguous
        condition that doesn't misfire when `current_preset` is None or a
        swap silently fails (raised `SwapError`s now abort the step via
        `_safe_step` instead of masquerading as success).
        """
        stop_on_max = auto_settings.stop_on_max.get()
        if not stop_on_max or auto_settings.check_ignore_automation():
            self._meso_detector.reset()
            return

        # All presets already capped this cycle — don't re-trigger swap
        if hasattr(config, 'consumables') and config.consumables.meso_capped:
            self._meso_detector.reset()
            return

        # The red v255 message, matched on a redness map in its right-aligned
        # band (see meso_cap.match_banner). It is re-posted on every blocked
        # pickup and scrolls with the message stack, so MesoCapDetector
        # confirms on strong hits recurring within a window, not a still streak.
        scale_x = config.capture.window.get('scale_x', 1.0) if config.capture else 1.0
        score, loc = match_banner(frame, utils.scale_template(MAX_MESO_RED), scale_x)
        if not self._meso_detector.update(score, loc):
            self._log_meso_streak(score)
            self._log_meso_best()
            return  # not yet confirmed across enough stable frames

        print(f"[MaxMeso] Confirmed message ({MESO_CONFIRM_HITS} strong hits, last={score:.3f})")

        config.state_manager.set_state(BotState.IDLE)
        print("[MaxMeso] Max meso reached")
        time.sleep(0.3)
        release_all_keys()

        # Plan the rotation on first cap detection this cycle
        if self._meso_rotation_queue is None:
            self._meso_rotation_queue = self._build_rotation_queue(config.current_preset)
            print(f"[MaxMeso] Rotation planned: {self._meso_rotation_queue}")

        if not self.travel_to_town('MaxMeso'):
            return

        swap_char = auto_settings.swap_char.get()
        if not swap_char:
            # Swapping disabled — store meso, suppress potions, and stay idle
            # in town (intentional: no further presets to rotate through).
            self._safe_step(storage.store_meso, 'Store meso', 'MaxMeso')
            if hasattr(config, 'consumables'):
                config.consumables.meso_capped = True
                print("[MaxMeso] Swap disabled — suppressing wealth/union potions, staying in town")
            self._meso_rotation_queue = None
            self._alert('siren', message='Max meso reached — no swap configured')
            return

        # Meso is account-wide since v255, so nothing is stored before swapping.

        # Rotation exhausted — every configured preset is capped. Park on the
        # main character, suppress potions until midnight, and keep farming.
        # (Empty queue is unambiguous: it doesn't misfire on a None preset or
        # a silently-failed swap the way the old loop-back check did.)
        if not self._meso_rotation_queue:
            self._complete_rotation('MaxMeso')
            return

        # Swap to the next preset in the rotation, then resume farming on it
        next_preset = self._meso_rotation_queue.pop(0)
        swap_steps = [
            (dailies.complete_dailies, 'Complete dailies'),
            (dailies.collect_union_coins, 'Collect union coins'),
            (cash_shop_win.store_pets, 'Store pets'),
            (lambda: character_swap.swap_to(next_preset), 'Swap character'),
            (cash_shop_win.retrieve_pets, 'Retrieve pets'),
            (dailies.start_dailies, 'Start dailies'),
        ]

        for fn, desc in swap_steps:
            if not self._safe_step(fn, desc, 'MaxMeso'):
                return

        self._resume_farming('MaxMeso')

    _MESO_STREAK_LOG_INTERVAL = 20  # frames between "streak building" lines

    _MESO_BEST_LOG_EVERY = 100   # frames (~5 s): live score visibility when nothing confirms
    _MESO_BEST_LOG_MIN = 0.5     # below this the red line is simply not on screen

    def _log_meso_best(self):
        """Every ~5 s, the best right-aligned score seen (diagnostics for misses)."""
        if self._frame_counter % self._MESO_BEST_LOG_EVERY != 0:
            return
        best = self._meso_detector.recent_best
        self._meso_detector.recent_best = 0.0
        if best >= self._MESO_BEST_LOG_MIN:
            print(f"[MaxMeso] best score last ~5 s: {best:.3f} (hit >= {MESO_HIT_SCORE})")

    def _log_meso_streak(self, score):
        """Throttled debug log while strong hits are accumulating (silent otherwise)."""
        if self._meso_detector.hit_count == 0:
            return
        if self._frame_counter % self._MESO_STREAK_LOG_INTERVAL != 0:
            return
        print(f"[MaxMeso] Hits building: score={score:.3f}, "
              f"hits={self._meso_detector.hit_count}/{MESO_CONFIRM_HITS}, "
              f"peak={self._meso_detector.peak_score:.3f}")

    def _complete_rotation(self, label: str):
        """Finish a max-meso rotation: park on preset 1, suppress potions, resume.

        Called when the rotation queue is empty — every configured preset has
        hit the cap. Returns to the main character (preset 1), retrieves pets,
        restarts dailies, and sets meso_capped so ConsumableManager stops
        pressing wealth/union potions until midnight resets it. Resumes farming
        on the main so the run keeps going (just without meso potions).
        """
        print("[MaxMeso] Full rotation complete — all presets capped")

        steps = []
        if config.current_preset != 1:
            steps.append((cash_shop_win.store_pets, 'Store pets'))
            steps.append((character_swap.swap_to_first, 'Swap to first'))
            steps.append((cash_shop_win.retrieve_pets, 'Retrieve pets'))
        steps.append((dailies.start_dailies, 'Start dailies'))

        for fn, desc in steps:
            if not self._safe_step(fn, desc, label):
                return

        if hasattr(config, 'consumables'):
            config.consumables.meso_capped = True
            print("[MaxMeso] Suppressing wealth/union potions until midnight")
        self._meso_rotation_queue = None
        self._resume_farming(label)

    # ==================================================================
    #  Swap helpers (shared by midnight + max meso flows)
    # ==================================================================

    def travel_to_town(self, label: str) -> bool:
        """Travel to Henesys and wait for the map to load.

        Returns True if successfully in town, False on failure (alerts user).
        """
        if not game_guide.travel_henesys():
            print(f"[{label}] Failed to initiate travel to Henesys")
            self._alert('siren', message=f'{label} failed — could not travel to town')
            return False

        if not wait_black_screen(timeout=15):
            print(f"[{label}] Black screen timeout after travel")

        # Verify we're in town (brief settle then check)
        time.sleep(1)
        from src.game.town_menu import town_menu
        for _ in range(3):
            if town_menu.is_in_town():
                print(f"[{label}] Arrived in town")
                return True
            time.sleep(1)

        # Couldn't confirm town but may still be in-game — proceed cautiously
        if self._check_in_game():
            print(f"[{label}] In game but couldn't confirm town — proceeding")
            return True

        self._alert('siren', message=f'{label} failed — not in game after travel')
        return False

    def _safe_step(self, fn, desc: str, label: str) -> bool:
        """Execute a single swap step with error handling.

        Returns True on success, False on failure (attempts recovery + alert).
        """
        try:
            print(f"[{label}] {desc}...")
            if fn() is False:
                # Steps such as store_pets/retrieve_pets report failure by
                # returning False; carrying on swapped characters with the
                # pets unequipped and unstored (Maple2, midnight 2026-11-30).
                print(f"[{label}] FAILED at '{desc}'")
                self._alert('siren', message=f"{label}: '{desc}' failed — swap stopped")
                self._recover_to_game(label)
                return False
            return True
        except Exception as e:
            print(f"[{label}] FAILED at '{desc}': {e}")
            self._recover_to_game(label)
            return False

    def _resume_farming(self, label: str):
        """Travel back to farming map, reset timers, and enable bot."""
        farm_start.resume_farming(label, prepare=self._load_swapped_character)

    @staticmethod
    def _load_swapped_character():
        """A swap only changes config.current_preset; load that character's command book and routine
        now, on its farming map, so the minimap is calibrated (and cached) for the right map."""
        if config.bot is not None:
            config.bot.request_preset(config.current_preset)
        if config.ardent:
            config.ardent.reset_timer()

    def _recover_to_game(self, label: str):
        """Attempt to close all dialogs and get back to a safe game state."""
        print(f"[{label}] Attempting recovery...")
        release_all_keys()
        MAX_ESC_PRESSES = 8
        for i in range(MAX_ESC_PRESSES):
            operational_press('esc', 1, down_time=0.3)
            time.sleep(0.5)
            if self._check_in_game():
                print(f"[{label}] Recovered after {i + 1} ESC presses")
                break

        if self._check_in_game():
            # Try to get back to farming
            self._resume_farming(label)
        else:
            self._alert('siren', message=f'{label} failed — manual intervention needed')

    # ==================================================================
    #  UI cleanup (periodic)
    # ==================================================================

    def _handle_unable_cc(self, frame, gray, height):
        """Dismiss 'unable to change channel' dialog (every 3rd frame)."""
        if self._frame_counter % 3 != 0:
            return
        bottom_half_gray = gray[height // 2:, :]
        if UNABLE_CC_HASH is not None and utils.hash_match(bottom_half_gray, UNABLE_CC_HASH, max_distance=12):
            unable_cc = utils.multi_match_roi(frame, UNABLE_CC_TEMPLATE, 'bottom_half',
                                              threshold=thresholds.UNABLE_CC, gray=gray)
            if len(unable_cc) > 0:
                press('esc', 1, down_time=0.4)

    def _handle_end_chat(self, frame, gray, height):
        """Dismiss end-chat dialog (every 5th frame)."""
        if self._frame_counter % 5 != 0:
            return
        bottom_half_gray = gray[height // 2:, :]
        if END_CHAT_HASH is not None and utils.hash_match(bottom_half_gray, END_CHAT_HASH, max_distance=12):
            end_chat = utils.multi_match_roi(frame, END_CHAT_TEMPLATE, 'bottom_half',
                                             threshold=thresholds.END_CHAT, gray=gray)
            if len(end_chat) > 0 and config.capture.window is not None:
                end_chat_pos = min(end_chat, key=lambda p: p[0])
                target = (
                    round(end_chat_pos[0] + config.capture.window['left']),
                    round(end_chat_pos[1] + config.capture.window['top'])
                )
                click(target, button='left')
                time.sleep(0.2)
                click(target, button='left')
                time.sleep(0.2)
                confirm_dx, _ = utils.scale_offset(_END_CHAT_CONFIRM_X, 0)
                click((target[0] + confirm_dx, target[1]), button='left')
                time.sleep(5)

    def _handle_stray_windows(self, frame):
        """Dismiss stray popup windows blocking the game UI.

        Runs every 30th frame (~1.5s). Only active in ENABLED state.
        Uses menu icon absence as signal that a window is covering the UI.
        Requires 3 consecutive misses (~4.5s) to avoid false positives
        from skill effects or brief visual transitions.
        """
        if self._frame_counter % 30 != 0:
            return
        if config.state_manager.state != BotState.ENABLED:
            self._stray_window_misses = 0
            return
        if MENU_ICON is None:
            return
        if is_black_screen(frame, threshold=0.5):
            self._stray_window_misses = 0
            return

        # Windows that leave the menu icon visible (game MENU, notices, website
        # panel) still block the character, so look for them explicitly first.
        from src.game.login_popups import login_popups
        if login_popups.dismiss_blocking(frame):
            self._stray_window_misses = 0
            return

        menu_matches = utils.multi_match(frame, MENU_ICON, threshold=thresholds.MENU_ICON)
        if menu_matches:
            self._stray_window_misses = 0
            return

        self._stray_window_misses += 1
        if self._stray_window_misses < 3:
            return

        print("[Notifier] Stray window detected — dismissing with ESC")
        operational_press('esc', 1, down_time=0.3)
        time.sleep(0.5)
        self._stray_window_misses = 0

    def _dismiss_stray_after_revive(self):
        """Press ESC to dismiss stray windows after revival.

        Stops when the menu icon becomes visible (game UI is clear)
        or after max attempts.
        """
        if MENU_ICON is None:
            return
        for i in range(5):
            time.sleep(0.3)
            frame = config.capture.frame
            if frame is None:
                continue
            menu_matches = utils.multi_match(frame, MENU_ICON, threshold=thresholds.MENU_ICON)
            if menu_matches:
                if i > 0:
                    print(f"[Revive] Cleared stray windows after {i} ESC press(es)")
                return
            operational_press('esc', 1, down_time=0.3)
        print("[Revive] Warning: could not confirm clear UI after 5 ESC presses")

    # ==================================================================
    #  Player detection & auto CC
    # ==================================================================

    def _handle_other_players(self, minimap, minimap_changed, auto_settings):
        """Detect other players and handle auto channel change."""
        if minimap_changed:
            if minimap.size == 0 or len(minimap.shape) < 3:
                return
            filtered = utils.filter_color(minimap, OTHER_RANGES)
            self._others = len(utils.multi_match(filtered, OTHER_TEMPLATE,
                                                 threshold=thresholds.OTHER_PLAYER))
        auto_cc = auto_settings.auto_cc.get()
        if auto_cc:
            if self._others:
                config.state_manager.set_state(BotState.CHANGING_CHANNELS)
                print("[AutoCC] Attempting channel change")
                release_all_keys()
                time.sleep(1)
                press(config.bot.config["Change Channel"], 1, down_time=0.4)
                press('right', 1, down_time=0.2)
                press('enter', 1, down_time=0.4)
                if not wait_black_screen(timeout=15):
                    print('[AutoCC] Black screen timed out')
                    self._alert('siren', message='Auto CC failed')
                    return
                print('[AutoCC] Complete, resuming bot')
                time.sleep(1)
                self.farm_again('AutoCC')
        else:
            if self._others != self._prev_others:
                if self._others > self._prev_others:
                    self._ping('ding')
                self._prev_others = self._others

    # ==================================================================
    #  Rune detection
    # ==================================================================

    def _handle_rune(self, minimap, minimap_changed):
        """Detect runes on minimap and alert if unsolved for too long."""
        now = time.time()
        if not config.bot.rune_active:
            matches = []
            if minimap_changed:
                if minimap.size == 0 or len(minimap.shape) < 3:
                    return
                filtered = utils.filter_color(minimap, RUNE_RANGES)
                matches = utils.multi_match(filtered, RUNE_TEMPLATE, threshold=thresholds.RUNE)
            self._rune_start_time = now
            if matches and config.routine.sequence:
                abs_rune_pos = (matches[0][0], matches[0][1])
                config.bot.rune_pos = utils.convert_to_relative(abs_rune_pos, minimap)
                distances = list(map(distance_to_rune, config.routine.sequence))
                index = np.argmin(distances)
                config.bot.rune_closest_pos = config.routine[index].location
                config.bot.rune_active = True
                self._ping('rune_appeared', volume=0.75)
        elif now - self._rune_start_time > self.rune_alert_delay:
            config.bot.rune_active = False
            self._alert('siren', message="Couldn't solve a rune")

    # ==================================================================
    #  Alerts & notifications
    # ==================================================================

    def _alert(self, name, volume=0.75, message="I'm stuck"):
        """
        Plays an alert to notify user of a dangerous event. Stops the alert
        once the key bound to 'Start/stop' is pressed.
        """
        # Preserve LOGIN state — don't clobber it with IDLE when alerting
        # after a disconnect detection
        if not config.state_manager.is_in_login_flow():
            config.state_manager.set_state(BotState.IDLE)
        config.listener.enabled = False
        self.mixer.load(get_alert_path(name))
        self.mixer.set_volume(volume)
        self.mixer.play(-1)
        notify_number(message)
        self._wait_for_stop_key()

    def _wait_for_stop_key(self):
        """Hold this thread until Start/stop is pressed, then silence the alert and give the hotkeys back.

        Also until the game closes: what the alert was about is gone then, and
        an alert raised after a login holds the login's thread, so the bot
        would restart the game and never log in (Maple2, 2026-12-16). And
        until the bot farms again: an alert of the notifier holds the watchers,
        and Maple farmed on for an hour with nobody looking for a death or a
        Lie Detector (2026-12-17).
        """
        config.listener.enabled = False
        while not self._stop_key_down():
            if config.state_manager.is_pre_login():
                print('[Alert] The game has closed: siren off, the bot goes on with the restart')
                break
            if config.state_manager.state == BotState.ENABLED:
                print('[Alert] The bot farms again: siren off, the watchers go on')
                break
            time.sleep(0.1)
        self._quiet()       # a sound device that fails must not skip the settle below
        time.sleep(self.KEY_SETTLE_S)
        config.listener.enabled = True

    def _sound_siren(self, message, volume=0.75):
        """The siren and the SMS of _alert without its wait for a key: the caller goes on working.

        The caller stops the siren (self.mixer.stop()). Neither a sound device
        that fails nor a slow SMS may hold the caller up.
        """
        try:
            self.mixer.load(get_alert_path('siren'))
            self.mixer.set_volume(volume)
            self.mixer.play(-1)
        except Exception as e:
            print(f'[Notifier] Siren not started: {e}')
        threading.Thread(target=notify_number, args=(message,), daemon=True).start()

    def _ping(self, name, volume=0.5):
        """A quick notification for non-dangerous events."""
        self.mixer.load(get_alert_path(name))
        self.mixer.set_volume(volume)
        self.mixer.play()


#################################
#       Helper Functions        #
#################################
def distance_to_rune(point):
    """
    Calculates the distance from POINT to the rune.
    :param point:   The position to check.
    :return:        The distance from POINT to the rune, infinity if it is not a Point object.
    """

    if isinstance(point, Point):
        return utils.distance(config.bot.rune_pos, point.location)
    return float('inf')

_DEBUG_FRAME_DIR = os.path.join('logs', 'debug_frames')
_BLACK_SCREEN_STD_DEV_THRESHOLD = 8.0  # Below this, frame is "flat" (uniform color, no texture)
DARK_PIXEL_LEVEL = 15                  # Gray level below which a pixel counts as dark
_STATUS_LOG_INTERVAL = 2.0             # Seconds between periodic dark_ratio status logs
_NONE_FRAME_LOG_EVERY = 10             # Log a warning every N consecutive None frames


def is_black_screen(frame=None, threshold=0.9, require_flat=False):
    """
    Check if the current frame is a black screen.
    Centralized function for consistent black screen detection across the codebase.

    :param frame:          Frame to check. If None, uses current capture frame.
    :param threshold:      Ratio of dark pixels (below DARK_PIXEL_LEVEL) to consider as black screen.
                           Default 0.9 (90% dark pixels). Use lower values for stricter detection.
    :param require_flat:   If True, also require low pixel variance (std dev below
                           _BLACK_SCREEN_STD_DEV_THRESHOLD) before calling it a black screen.
                           A true loading screen is dark AND uniform; a legitimately dark game
                           frame (e.g. a dim map or a dark UI background) still has texture/edges.
    :return:               True if black screen detected, False otherwise.
    """
    if frame is None:
        frame = config.capture.frame
    if frame is None:
        return False

    height, width = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    dark_ratio = np.count_nonzero(gray < DARK_PIXEL_LEVEL) / height / width
    is_dark = dark_ratio > threshold

    if not require_flat:
        return is_dark
    return is_dark and float(np.std(gray)) < _BLACK_SCREEN_STD_DEV_THRESHOLD


FIGURE_FAMILY = 'figure'
VIOLETTA_FAMILY = 'violetta'


def _signed(score):
    """A score for the log: signed, two places; 'not told' for None."""
    return 'not told' if score is None else f'{score:+.2f}'


def _save_notice_evidence(session, frame, before, detection):
    """What was on screen when a notice was detected, written off the clicking thread.

    Into SESSION: detected.png, detection.json (when, in the clock of the
    logs' 'captured_at', and where), the frames seen just before
    (before_NN.png, before.jsonl). Also the usual debug shot and the rolling
    buffer (logs/debug). BEFORE: (loop time, capture time, frame) per frame.
    """
    try:
        os.makedirs(session, exist_ok=True)
        with open(os.path.join(session, 'detection.json'), 'w', encoding='utf-8') as f:
            json.dump(detection, f, indent=1)
        cv2.imwrite(os.path.join(session, 'detected.png'), frame, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        lines = []
        for n, (seen_at, captured_at, image) in enumerate(before):
            name = f'before_{n:02d}.png'
            cv2.imwrite(os.path.join(session, name), image, [cv2.IMWRITE_PNG_COMPRESSION, 1])
            lines.append({'file': name, 'seen_at': seen_at, 'captured_at': captured_at,
                          's_before_detection': round(detection['detected_at'] - seen_at, 3)})
        with open(os.path.join(session, 'before.jsonl'), 'w', encoding='utf-8') as f:
            for line in lines:
                f.write(json.dumps(line) + '\n')
        debug_shots.save(Notifier.STARBURST_CATEGORY, 'detected', frame)
    except (OSError, cv2.error) as e:
        print(f'[Starburst] evidence not saved: {e}')
    _freeze_evidence('lie_starburst')


def _freeze_evidence(reason):
    """Keep the rolling frames that led up to an incident (logs/debug/incident)."""
    try:
        debug_shots.freeze(reason)
    except Exception as e:
        print(f'[Notifier] Incident frames not kept: {e}')


def _save_debug_frame(frame, reason):
    """Save FRAME to logs/debug_frames/ for post-mortem inspection of a detection failure."""
    if frame is None:
        print("[!] No frame available to save for debug capture")
        return

    os.makedirs(_DEBUG_FRAME_DIR, exist_ok=True)
    timestamp = time.strftime('%Y%m%d_%H%M%S')
    path = os.path.join(_DEBUG_FRAME_DIR, f'{timestamp}_{reason}.png')
    cv2.imwrite(path, frame)
    print(f"[Debug] Saved frame to '{path}'")


def wait_black_screen(timeout=None, confirm_frames=3, abort=None):
    """
    Waits for the black screen to clear.
    Uses adaptive timing based on system performance.
    Requires multiple consecutive non-black frames for confirmation to avoid false positives.
    Logs periodic progress and saves a debug frame on timeout for post-mortem diagnosis.

    :param timeout:         Maximum seconds to wait before giving up. Uses adaptive default if None.
    :param confirm_frames:  Number of consecutive non-black frames required to confirm clear.
    :param abort:           Called each poll; True stops the wait at once (returns False).
    :return:                True if map loaded, False if timed out or aborted.
    """
    if timeout is None:
        # Adaptive timeout based on system performance
        timeout = timing.get('teleport_wait') * 4
        timeout = max(15, min(60, timeout))

    print(f"Waiting for black screen to clear (timeout={timeout}s, confirm_frames={confirm_frames})")
    start_time = time.time()
    poll_interval = timing.get('frame_stabilize')
    clear_count = 0    # Count consecutive non-black frames
    none_count = 0      # Count consecutive None frames from capture
    last_frame = None
    last_log_time = start_time

    while True:
        now = time.time()

        # Check for timeout
        if now - start_time > timeout:
            print(f"[!] Black screen timeout after {timeout}s")
            _save_debug_frame(last_frame, 'black_screen_timeout')
            _freeze_evidence('black_screen_timeout')
            return False

        if abort is not None and abort():
            print("[BlackScreen] wait aborted")
            return False

        frame = config.capture.frame
        if frame is None:
            none_count += 1
            if none_count % _NONE_FRAME_LOG_EVERY == 0:
                print(f"[!] Capture has returned None for {none_count} consecutive frames")
            time.sleep(poll_interval)
            continue
        none_count = 0
        last_frame = frame

        # Use centralized is_black_screen with stricter threshold for "is clear" check
        if not is_black_screen(frame, threshold=0.05):
            clear_count += 1
            if clear_count >= confirm_frames:
                elapsed = time.time() - start_time
                print(f"Black screen cleared after {elapsed:.2f}s")
                return True
        else:
            clear_count = 0  # Reset if we see a black frame again

        if now - last_log_time > _STATUS_LOG_INTERVAL:
            height, width = frame.shape[:2]
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            dark_ratio = np.count_nonzero(gray < DARK_PIXEL_LEVEL) / height / width
            print(f"[Debug] Waiting for clear... dark_ratio={dark_ratio:.3f} (target < 0.05)")
            last_log_time = now

        time.sleep(poll_interval)  # Adaptive polling
