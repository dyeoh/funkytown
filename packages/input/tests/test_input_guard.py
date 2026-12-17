"""Key names, the fake backend, key state and the held-key guard."""

from __future__ import annotations

import threading

import pytest
from maple_core.errors import AbortedError
from maple_core.timing import AbortToken, Deadline, FakeClock
from maple_input.backend import BUTTON_DOWN, KEY_DOWN, KEY_UP, FakeBackend, InputBackendError
from maple_input.guard import KeyGuard
from maple_input.keys import KEYS, MODIFIERS, Key, UnknownKeyError, canonical, known_keys, resolve
from maple_input.keystate import DOWN_NOW, FakeKeyState, WindowsKeyState, first_down, wait_for_press
from structlog.testing import capture_logs

A, B, C, LEFT, ALT = (resolve(name) for name in ("a", "b", "c", "left", "alt"))


def downs(backend: FakeBackend) -> list[str]:
    return [what for kind, what in backend.sent() if kind == KEY_DOWN]


def ups(backend: FakeBackend) -> list[str]:
    return [what for kind, what in backend.sent() if kind == KEY_UP]


# --- key names ----------------------------------------------------------------------------


def test_a_key_is_found_by_its_name_in_any_case_and_by_its_aliases():
    assert resolve("a") == Key("a", "a", 0x41)
    assert resolve("F10") == Key("f10", "f10", 0x79)
    assert resolve("escape") is resolve("esc")
    assert resolve("PageUp") is resolve("page up")
    assert resolve("return").name == "enter"
    assert resolve("control").name == "ctrl"
    assert canonical("DEL") == "delete"
    assert canonical("Nonsense") == "nonsense"  # lower case, and left alone


@pytest.mark.parametrize(
    ("name", "driver_name"),
    [
        ("page up", "pageup"),
        ("page down", "pagedown"),
        ("caps lock", "capslock"),
        ("num lock", "numlock"),
        ("scroll lock", "scrolllock"),
        ("left", "left"),
        ("'", "'"),
    ],
)
def test_the_driver_spells_a_few_names_without_the_space(name: str, driver_name: str):
    assert resolve(name).driver_name == driver_name


@pytest.mark.parametrize("name", ["", " ", " a", "a ", "page_up", "f13", "mouse1", "ctrl+a"])
def test_a_name_that_is_not_a_key_is_an_error(name: str):
    with pytest.raises(UnknownKeyError, match="unknown key"):
        resolve(name)


def test_the_table_holds_every_key_once():
    keys = known_keys()
    assert len(keys) == len(KEYS) == 80
    assert len({key.vk for key in keys}) == len(keys)
    assert len({key.driver_name for key in keys}) == len(keys)
    assert {"shift", "ctrl", "alt"} == MODIFIERS <= set(KEYS)
    assert [resolve(str(digit)).vk for digit in range(10)] == list(range(0x30, 0x3A))
    assert (resolve("f1").vk, resolve("f12").vk, resolve("z").vk) == (0x70, 0x7B, 0x5A)


# --- the fake backend ---------------------------------------------------------------------


def test_the_fake_backend_writes_down_events_with_the_clocks_time():
    clock = FakeClock(10.0)
    backend = FakeBackend(clock)
    backend.key_down(A)
    clock.advance(0.5)
    backend.move_to(300, 200)
    backend.button_down("left")
    backend.button_up("left")
    backend.key_up(A)
    assert backend.sent() == [
        ("key_down", "a"),
        ("move", "300,200"),
        ("button_down", "left"),
        ("button_up", "left"),
        ("key_up", "a"),
    ]
    assert [event.at for event in backend.events] == [10.0, 10.5, 10.5, 10.5, 10.5]
    assert backend.cursor_position() == (300, 200)


def test_the_fake_backend_can_fail_once_or_for_good():
    backend = FakeBackend()
    backend.fail_next(BUTTON_DOWN)
    backend.key_down(A)  # another kind of event is not affected
    with pytest.raises(InputBackendError, match="failed once"):
        backend.button_down("left")
    backend.button_down("left")
    backend.broken = True
    with pytest.raises(InputBackendError, match="broken"):
        backend.key_up(A)
    assert backend.sent() == [("key_down", "a"), ("button_down", "left")]


# --- key state ----------------------------------------------------------------------------


def test_only_the_down_now_bit_means_down(monkeypatch: pytest.MonkeyPatch):
    from maple_input import keystate

    reported = {A.vk: DOWN_NOW | 1, B.vk: 1, C.vk: 0}  # B was pressed since the last call but is up now
    monkeypatch.setattr(keystate, "_async_key_state", lambda vk: reported.get(vk, 0))
    state = WindowsKeyState()
    assert state.is_down(A) is True
    assert state.is_down(B) is False
    assert state.is_down(C) is False


def test_the_first_key_down_is_found_in_table_order():
    state = FakeKeyState({"z", "f5"})
    assert first_down(state) == resolve("z")  # letters come before the function keys
    assert first_down(state, (A, B)) is None
    assert first_down(FakeKeyState()) is None


def test_waiting_for_a_press_returns_the_key_once_it_is_up_again():
    clock = FakeClock()
    f10 = resolve("f10")

    class Scripted:
        """F10 goes down after two looks at it, stays down for three, then is up."""

        def __init__(self) -> None:
            self.looks = 0

        def is_down(self, key: Key) -> bool:
            if key is not f10:
                return False
            self.looks += 1
            return 3 <= self.looks <= 5

    state = Scripted()
    assert wait_for_press(state, Deadline.after(5.0, clock), clock=clock) == f10
    assert state.looks == 6  # it was watched until it came up
    assert clock.now() < 1.0  # and that took polls, not the deadline


def test_waiting_for_a_press_gives_up_at_the_deadline_and_can_be_aborted():
    clock = FakeClock()
    assert wait_for_press(FakeKeyState(), Deadline.after(0.1, clock), clock=clock) is None
    assert clock.now() >= 0.1
    abort = AbortToken()
    abort.fire("closed")
    with pytest.raises(AbortedError):
        wait_for_press(FakeKeyState(), Deadline.after(5.0, clock), abort, clock)
    stuck = FakeKeyState({"a"})  # never let go: the deadline ends the wait, and that was not a press
    assert wait_for_press(stuck, Deadline.after(0.2, clock), clock=clock) is None


# --- the guard: step keys -----------------------------------------------------------------


def test_a_key_put_down_is_tracked_until_it_is_let_up():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.down(A)
    guard.down(LEFT)
    assert guard.down_keys == {A, LEFT}
    assert guard.up(A) is True
    assert guard.down_keys == {LEFT}
    assert backend.sent() == [("key_down", "a"), ("key_down", "left"), ("key_up", "a")]


def test_a_key_up_always_reaches_the_driver_tracked_or_not():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    assert guard.up(A) is True  # never pressed through the guard
    guard.down(B)
    guard.up(B)
    guard.up(B)  # a second time
    assert ups(backend) == ["a", "b", "b"]


def test_a_key_that_could_not_be_put_down_is_not_tracked_and_the_error_is_raised():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    backend.fail_next(KEY_DOWN)
    with capture_logs() as logs, pytest.raises(InputBackendError):
        guard.down(A)
    assert guard.down_keys == frozenset()
    assert [entry["event"] for entry in logs] == ["input.backend_failed"]


def test_a_failing_backend_is_reported_once_per_streak():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    backend.broken = True
    with capture_logs() as logs:
        for key in (A, B, C):
            with pytest.raises(InputBackendError):
                guard.down(key)
    assert [entry["event"] for entry in logs] == ["input.backend_failed"]
    backend.broken = False
    guard.down(A)  # it works again: the streak is over
    backend.broken = True
    with capture_logs() as again, pytest.raises(InputBackendError):
        guard.down(B)
    assert [entry["event"] for entry in again] == ["input.backend_failed"]


def test_a_key_up_that_fails_is_logged_not_raised_and_the_key_stays_tracked():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.down(A)
    backend.fail_next(KEY_UP)
    with capture_logs() as logs:
        assert guard.up(A) is False
    assert [(entry["event"], entry["key"]) for entry in logs] == [("input.key_up_failed", "a")]
    assert guard.down_keys == {A}
    assert guard.release_all() == 1  # the next release tries again
    assert guard.down_keys == frozenset()
    assert ups(backend) == ["a"]


def test_a_held_key_is_released_however_the_block_ends():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    with guard.held(LEFT):
        assert guard.down_keys == {LEFT}
    with pytest.raises(RuntimeError, match="step failed"), guard.held(A):
        raise RuntimeError("step failed")
    assert guard.down_keys == frozenset()
    assert backend.sent() == [("key_down", "left"), ("key_up", "left"), ("key_down", "a"), ("key_up", "a")]


# --- the guard: holds ---------------------------------------------------------------------


def test_a_hold_is_pressed_and_remembered_and_a_release_forgets_it():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.hold(A)
    guard.hold(B, send=False)  # only the wish
    assert guard.holds == {A, B}
    assert downs(backend) == ["a"]
    assert guard.release(A) is True
    assert guard.holds == {B}
    assert ups(backend) == ["a"]


def test_suspending_lifts_the_holds_and_resuming_presses_them_again():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.hold(A)
    guard.down(LEFT)  # a step key is not a hold: a suspension leaves it alone
    with guard.suspended():
        assert guard.suspended_now
        assert ups(backend) == ["a"]
    assert not guard.suspended_now
    assert downs(backend) == ["a", "left", "a"]
    assert guard.down_keys == {LEFT}


def test_nested_suspensions_act_once_on_the_way_in_and_once_on_the_way_out():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.hold(A)
    assert guard.suspend() is True
    assert guard.suspend() is False  # already lifted
    assert guard.resume() is False  # still suspended once
    assert ups(backend) == ["a"]
    assert downs(backend) == ["a"]
    assert guard.resume() is True
    assert downs(backend) == ["a", "a"]
    assert guard.resume() is False  # nothing open: nothing happens
    assert downs(backend) == ["a", "a"]


def test_a_hold_given_up_while_suspended_is_not_pressed_again():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.hold(A)
    guard.hold(B)
    with guard.suspended():
        guard.release(B)
    assert sorted(downs(backend)) == ["a", "a", "b"]
    assert guard.holds == {A}


def test_resuming_without_sending_only_closes_the_suspension():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.hold(A)
    guard.suspend()
    assert guard.resume(send=False) is False
    assert not guard.suspended_now
    assert downs(backend) == ["a"]
    assert guard.holds == {A}  # still wanted


def test_releasing_the_holds_lets_them_up_forgets_them_and_closes_any_suspension():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.hold(A)
    guard.hold(B)
    guard.suspend()
    assert guard.release_holds() == 2
    assert guard.holds == frozenset()
    assert not guard.suspended_now
    assert guard.resume() is False
    assert downs(backend).count("a") == 1


# --- the guard: the stop ------------------------------------------------------------------


def test_release_all_lets_everything_up_and_forgets_every_hold():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.down(LEFT)
    guard.hold(A)
    with capture_logs() as logs:
        assert guard.release_all() == 2
    assert sorted(ups(backend)) == ["a", "left"]
    assert guard.down_keys == guard.holds == frozenset()
    assert logs[-1] == {"event": "input.released_all", "key_count": 2, "swept": False, "log_level": "info"}
    assert guard.release_all() == 0  # nothing left


def test_a_stop_while_suspended_is_not_undone_when_the_suspension_ends():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.hold(A)
    guard.hold(B)
    with guard.suspended():  # a rune is being solved: the holds are up
        assert guard.release_all() == 0  # the stop: nothing is down, but the wishes are forgotten
    assert downs(backend).count("a") == 1  # not pressed again on the way out
    assert guard.holds == frozenset()


def test_a_stop_from_another_thread_while_suspended_is_not_undone():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.hold(A)
    inside, stopped = threading.Event(), threading.Event()

    def bot_thread() -> None:
        with guard.suspended():
            inside.set()
            assert stopped.wait(5.0)

    def stop_thread() -> None:
        assert inside.wait(5.0)
        guard.release_all()
        stopped.set()

    threads = [threading.Thread(target=bot_thread), threading.Thread(target=stop_thread)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10.0)
        assert not thread.is_alive()
    assert downs(backend) == ["a"]
    assert guard.holds == frozenset()


def test_a_hold_made_after_a_stop_is_pressed_again_by_a_later_suspension():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.hold(A)
    guard.release_all()
    guard.hold(B)  # farming again
    with guard.suspended():
        pass
    assert downs(backend) == ["a", "b", "b"]


def test_the_lock_is_not_held_while_the_backend_is_called():
    guard_holder: list[KeyGuard] = []

    class Probing(FakeBackend):
        def key_up(self, key: Key) -> None:
            assert guard_holder[0].down_keys is not None  # would deadlock if the guard's lock were held
            super().key_up(key)

        def key_down(self, key: Key) -> None:
            assert guard_holder[0].holds is not None
            super().key_down(key)

    backend = Probing()
    guard = KeyGuard(backend, FakeKeyState({"c"}))
    guard_holder.append(guard)
    guard.down(A)
    guard.hold(B)
    with guard.suspended():
        pass
    guard.release(B)
    guard.release_holds()
    guard.sweep()
    guard.release_all(sweep=True)
    assert len(backend.events) >= 6


# --- the guard: the sweep -----------------------------------------------------------------


def test_the_sweep_lets_up_what_windows_reports_down_and_says_which_it_did_not_know_of():
    backend = FakeBackend()
    state = FakeKeyState({"a", "alt"})
    guard = KeyGuard(backend, state)
    guard.down(A)  # known to the guard; alt is not
    with capture_logs() as logs:
        swept = guard.sweep()
    assert set(swept) == {A, ALT}
    assert sorted(ups(backend)) == ["a", "alt"]
    assert guard.down_keys == frozenset()
    assert [(entry["event"], entry["key"]) for entry in logs] == [("input.swept_key", "alt")]


def test_the_sweep_can_be_limited_to_some_keys_and_leaves_holds_wanted():
    backend = FakeBackend()
    guard = KeyGuard(backend, FakeKeyState({"a", "alt", "b"}))
    guard.hold(B)
    assert set(guard.sweep((A, B))) == {A, B}  # alt is not on the list: left alone
    assert sorted(ups(backend)) == ["a", "b"]
    assert guard.holds == {B}  # still wanted: a later resume presses it again
    assert guard.down_keys == frozenset()


def test_without_a_key_state_nothing_is_swept():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.down(A)
    assert guard.sweep() == ()
    assert guard.release_all(sweep=True) == 1
    assert ups(backend) == ["a"]


def test_release_all_with_a_sweep_also_lets_up_keys_the_guard_did_not_press():
    backend = FakeBackend()
    guard = KeyGuard(backend, FakeKeyState({"alt"}))  # a modifier stuck from before the guard existed
    guard.down(A)
    with capture_logs() as logs:
        assert guard.release_all(sweep=True) == 2
    assert sorted(ups(backend)) == ["a", "alt"]
    assert logs[-1]["swept"] is True


def test_a_swept_key_that_cannot_be_let_up_is_tracked_for_the_next_try():
    backend = FakeBackend()
    guard = KeyGuard(backend, FakeKeyState({"alt"}))
    backend.fail_next(KEY_UP)
    assert guard.sweep() == ()
    assert guard.down_keys == {ALT}
    assert guard.release_all() == 1


# --- the guard: a stop at the worst moment --------------------------------------------------


class StopsDuringKeyDown(FakeBackend):
    """A backend during whose next key-down a stop arrives, as from another thread."""

    def __init__(self) -> None:
        super().__init__()
        self.guard: KeyGuard | None = None
        self.armed = False

    def key_down(self, key: Key) -> None:
        super().key_down(key)
        if self.armed and self.guard is not None:
            self.armed = False
            self.guard.release_all()


def _stopping() -> tuple[StopsDuringKeyDown, KeyGuard]:
    backend = StopsDuringKeyDown()
    guard = KeyGuard(backend)
    backend.guard = guard
    return backend, guard


def test_a_stop_that_arrives_while_a_key_is_going_down_does_not_leave_it_down():
    backend, guard = _stopping()
    backend.armed = True
    guard.down(A)
    assert backend.sent()[0] == ("key_down", "a")
    assert backend.sent()[-1] == ("key_up", "a")  # the last word on the key is up
    assert guard.down_keys == frozenset()


def test_a_stop_that_arrives_while_a_hold_is_going_down_does_not_leave_it_down():
    backend, guard = _stopping()
    backend.armed = True
    guard.hold(A)
    assert backend.sent()[-1] == ("key_up", "a")
    assert guard.holds == guard.down_keys == frozenset()


def test_a_stop_that_arrives_while_holds_are_pressed_again_ends_the_pressing():
    backend, guard = _stopping()
    for key in (A, B, C):
        guard.hold(key)
    guard.suspend()
    backend.events.clear()
    backend.armed = True
    guard.resume()
    pressed = downs(backend)
    assert len(pressed) == 1  # the stop came during the first one: the other two were never pressed
    assert backend.sent()[-1] == ("key_up", pressed[0])  # and that one came up again
    assert guard.holds == guard.down_keys == frozenset()


def test_a_hold_that_could_not_be_put_down_is_not_a_hold():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    backend.fail_next(KEY_DOWN)
    with pytest.raises(InputBackendError):
        guard.hold(A)
    assert guard.holds == frozenset()
    guard.hold(B)
    backend.fail_next(KEY_DOWN)
    with pytest.raises(InputBackendError):
        guard.hold(B)  # pressing it again failed: it is still the hold it was
    assert guard.holds == {B}


def test_a_second_key_down_that_fails_does_not_untrack_the_first():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.down(A)
    backend.fail_next(KEY_DOWN)
    with pytest.raises(InputBackendError):
        guard.down(A)
    assert guard.down_keys == {A}  # it is still down from the first time


def test_after_a_stop_in_an_unclosed_suspension_the_next_cycle_works():
    backend = FakeBackend()
    guard = KeyGuard(backend)
    guard.hold(A)
    guard.suspend()  # a buff began ... and the bot was stopped before its matching resume
    guard.release_all()
    assert not guard.suspended_now
    backend.events.clear()
    guard.hold(B)  # farming again
    assert guard.suspend() is True
    assert guard.resume() is True
    assert backend.sent() == [("key_down", "b"), ("key_up", "b"), ("key_down", "b")]
    assert guard.resume() is False  # the stale resume of the interrupted buff, should it still come
