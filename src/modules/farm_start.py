"""The one way the bot starts farming by itself.

Nine paths used to set the bot to ENABLED on their own, and none looked at the map first: after a travel the
game had ignored, Maple farmed in Henesys (2026-12-16). Now:

* ``resume_farming`` travels to the farming bookmark, checks the arrival and starts;
* ``start_farming`` is for paths that did not travel: it starts unless the character is in town or on a loading
  screen.

Only town and loading refuse a start. When every try fails, the trip is repeated every NIGHT_EVERY_S for
NIGHT_FOR_S: a lag at 3 am must not cost the night. The start/stop key, or the client closing, ends a trip.
"""

import json
import os
import threading
import time
import winsound
from enum import Enum

from src.common import config, debug_shots, key_state, sysinfo, utils
from src.common.bot_state import BotState
from src.common.vkeys import operational_press, release_all_keys
from src.game import location
from src.game.location import Location
from src.game.world_map import world_map

TRIES = 3
RETRY_DELAY_S = 3.0
NIGHT_EVERY_S = 300.0
NIGHT_FOR_S = 3600.0
NAP_S = 0.1                  # a key press during a wait is seen within this
KEY_RELEASE_S = 5.0          # the key that cancelled a trip must be up before the hotkeys read it again
CANCEL_SETTLE_S = 1.0        # a key press that ended a trip does not also start the bot
RECALIBRATE_S = 10.0
ENDING_S = 60.0              # a trip that was interrupted may need this long to leave the step it is in
LOG_PATH = os.path.join('travel', 'trips.jsonl')     # under logs/debug


class Started(Enum):
    YES = 'started'
    NO = 'not started'
    LOADING = 'still loading'


class FarmStart:
    """Trips to the farming map and the check before farming. One trip at a time."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._cancelled_at = None
        self._active = False
        self._gone = False               # the bot left IDLE during the trip (client closed, login, jail)

    @property
    def active(self) -> bool:
        """True while a trip (or the wait between two) is under way."""
        return self._active

    def cancel(self) -> bool:
        """The start/stop key during a trip: gives the trip up. True if the press was for a trip."""
        if self._active:
            self._cancel.set()
            self._wait_key_up()
            return True
        return self._cancelled_at is not None and time.perf_counter() - self._cancelled_at < CANCEL_SETTLE_S

    # --- the two ways to start ----------------------------------------------------------

    def resume_farming(self, label: str, prepare=None) -> bool:
        """Stop, travel to the farming bookmark, check the arrival, then farm. True if the bot farms.

        PREPARE runs on the farming map before the start (a swap loads the character's routine there).
        """
        if not self._begin():
            print(f'[{label}] Another trip to the farming map is under way')
            return False
        given_up = False
        try:
            manager = config.state_manager
            if manager.is_in_login_flow() or manager.is_pre_login():
                print(f'[{label}] Not in game: no trip to the farming map')
                return False
            manager.set_state(BotState.IDLE)
            release_all_keys()
            if self._reach_farm(label):
                return self._start(label, prepare)
            given_up = not self._interrupted()
            return False
        finally:
            if self._cancel.is_set():
                print(f'[{label}] Trip stopped with the start/stop key: the bot stays idle')
                self._wait_key_up()
                self._cancelled_at = time.perf_counter()
            self._active = False
            if given_up:
                print(f'[{label}] Could not reach the farming map: the bot stays idle')
                config.notifier.alert_travel_failed(label)

    def start_farming(self, label: str, here: Location | None = None) -> Started:
        """Farm again where the character is, unless that is town (then travel first) or a loading screen.

        HERE: the location, if the caller has just looked.
        """
        before = config.state_manager.state
        if here is None:
            here = location.wait_loaded()
        if config.state_manager.state is not before:
            print(f'[{label}] Not starting: the bot went {config.state_manager.state.value} meanwhile')
            return Started.NO
        if here is Location.LOADING:
            print(f'[{label}] Not starting: the loading screen does not go')
            return Started.LOADING
        if here is Location.TOWN:
            print(f'[{label}] In town: travelling to the farming map first')
            return Started.YES if self.resume_farming(label) else Started.NO
        if here is Location.UNKNOWN and config.notifier.relogin_if_disconnected():
            return Started.NO
        config.state_manager.set_state(BotState.ENABLED)
        return Started.YES

    # --- a trip ---------------------------------------------------------------------------

    def _begin(self) -> bool:
        """Claim the trip. One that was interrupted (a new login) is given the time to end first."""
        deadline = time.perf_counter() + ENDING_S
        while True:
            with self._lock:
                if not self._active:
                    self._active = True
                    self._cancel.clear()
                    return True
                ending = self._cancel.is_set() or self._gone
            if not ending or time.perf_counter() >= deadline:
                return False
            time.sleep(NAP_S)

    def _reach_farm(self, label: str) -> bool:
        if self._try(label):
            return True
        if self._interrupted():
            return False
        config.notifier.warn_travel_failed(label, int(NIGHT_EVERY_S // 60))
        for _ in range(int(NIGHT_FOR_S // NIGHT_EVERY_S)):
            if not self._nap(NIGHT_EVERY_S):
                return False
            print(f'[{label}] Trying the farming map again')
            if self._try(label):
                return True
        return False

    def _try(self, label: str) -> bool:
        """Up to TRIES trips."""
        for attempt in range(1, TRIES + 1):
            started = time.perf_counter()
            arrived = world_map.travel_to_bookmark(self._interrupted)
            self._write(label, attempt, arrived, time.perf_counter() - started)
            if arrived:
                return True
            if self._interrupted():
                return False
            print(f'[{label}] Trip to the farming map failed ({attempt}/{TRIES}): {world_map.last.get("outcome")}')
            release_all_keys()
            if self._there_already():
                print(f'[{label}] The character is on the farming map already')
                return True
            if config.notifier.relogin_if_disconnected():
                return False
            if not world_map.last.get('clicked'):
                # Nothing was confirmed, so no travel can be under way: close whatever kept the map from opening.
                operational_press('esc', 1, down_time=0.3)
            if not self._nap(RETRY_DELAY_S):
                return False
        return False

    @staticmethod
    def _there_already() -> bool:
        """Out of town and the minimap is the farming map's: no trip was needed (a map that forbids travel, a short black)."""
        return location.where() is Location.AWAY and config.capture.minimap_is_saved_one() is True

    def _start(self, label: str, prepare) -> bool:
        if prepare is not None:
            prepare()
        self._recalibrate()
        if self._interrupted():
            return False
        if config.bot is not None:
            config.bot.rune_active = False
        config.state_manager.set_state(BotState.ENABLED)
        utils.print_state()
        winsound.Beep(784, 333)     # G5, as the start key
        print(f'[{label}] Farming')
        return True

    def _recalibrate(self):
        """Measure the minimap on the farming map; a capture that has stopped must not hold the start for ever."""
        config.capture.calibrated = False
        deadline = time.perf_counter() + RECALIBRATE_S
        while not config.capture.calibrated and time.perf_counter() < deadline and not self._interrupted():
            time.sleep(NAP_S)
        if config.capture.calibrated and config.gui is not None:
            config.gui.edit.minimap.redraw()

    # --- interruptions ------------------------------------------------------------------

    def _interrupted(self) -> bool:
        """True when the trip is to end: the start/stop key, or the bot is no longer idle (client closed, login, jail)."""
        if not self._cancel.is_set() and _stop_key_down():
            self._cancel.set()
        self._gone = config.state_manager.state is not BotState.IDLE
        return self._cancel.is_set() or self._gone

    def _nap(self, seconds: float) -> bool:
        """Wait SECONDS; False as soon as the trip is interrupted."""
        deadline = time.perf_counter() + seconds
        while time.perf_counter() < deadline:
            if self._interrupted():
                return False
            time.sleep(NAP_S)
        return not self._interrupted()

    @staticmethod
    def _wait_key_up():
        deadline = time.perf_counter() + KEY_RELEASE_S
        while _stop_key_down() and time.perf_counter() < deadline:
            time.sleep(NAP_S)

    # --- evidence -------------------------------------------------------------------------

    @staticmethod
    def _write(label, attempt, arrived, took_s):
        """One line per trip in logs/debug/travel/trips.jsonl (read through the status server)."""
        line = {'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'label': label, 'attempt': attempt, 'arrived': arrived,
                'took_s': round(took_s, 1), **world_map.last}
        try:
            line['free_mb'] = sysinfo.free_memory_mb()
            line['minimap_is_saved_one'] = config.capture.minimap_is_saved_one()     # only noted so far
            path = os.path.join(debug_shots.DEBUG_ROOT, LOG_PATH)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(line) + '\n')
        except Exception as e:   # evidence must never stop a trip
            print(f'[Travel] trip not logged: {e}')


def _stop_key_down() -> bool:
    try:
        return bool(key_state.is_pressed(config.listener.config['Start/stop']))
    except Exception:
        return False


farm_start = FarmStart()
