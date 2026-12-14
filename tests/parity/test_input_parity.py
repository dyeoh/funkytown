"""Parity: the legacy bot's input through ``maple_input`` against the legacy input code.

The legacy side is ``legacy_input_reference``, a frozen verbatim copy of the input
parts of ``src/common/vkeys.py``, ``key_state.py`` and ``vm_detect.py`` at
``legacy-baseline`` (main @ c59e09e6). The new side is today's ``src/common/vkeys.py``,
the adapter over ``maple_input``.

Both sides are run on a stand-in for the driver package (``Driver`` below) that sends
nothing: it writes down each event with the time on a fake clock, and waits as
interception-python does (25 ms after a key event, 30 ms after a mouse button, unless
told otherwise). So what is compared is what would have reached the driver, and when.

Gate (docs/port-backlog.md, R2 input): the same events at the same times for keys,
aliases, clicks, owner-dropped calls, mobbing holds and their suspension, and
release-all; the same lines printed; the same answer from the key state, the VM rule
and the mouse self-test.
"""

from __future__ import annotations

import random
from types import SimpleNamespace

import pytest
from maple_core.timing import FakeClock
from maple_input import driver as driver_module
from maple_input import keystate
from maple_input.devices import looks_virtual
from maple_input.driver import InterceptionBackend
from maple_input.keys import KEYS
from maple_input.keystate import WindowsKeyState
from src.common import config, vkeys

from . import legacy_input_reference as legacy

DOWN = 0x8000
OTHER_THREAD = -1  # a thread id that is never the test's own
ALIASES = (
    "escape",
    "pageup",
    "pagedown",
    "capslock",
    "caps",
    "numlock",
    "scrolllock",
    "del",
    "ins",
    "bs",
    "return",
    "control",
)


class Driver:
    """interception-python, as far as the bot uses it: records instead of sending, on a fake clock."""

    KEY_PRESS_DELAY, MOUSE_BUTTON_DELAY = 0.025, 0.03

    def __init__(
        self, hardware: dict[int, str | None] | None = None, moving: set[int] | None = None, mouse: int = 11
    ):
        self.clock = FakeClock(50.0)
        self.events: list[tuple[float, str, str]] = []
        self.mouse, self.keyboard = mouse, 1
        self.moving = {11} if moving is None else moving
        self.raising: set[int] = set()
        self.cursor = (900, 500)
        self.down_vks: set[int] = set()
        self.inputs = self  # legacy reaches the slots through `interception.inputs`
        devices = {
            slot: SimpleNamespace(get_HWID=lambda hwid=hwid: hwid) for slot, hwid in (hardware or {}).items()
        }
        self._g_context = SimpleNamespace(devices=devices)

    def _note(self, kind: str, what: str) -> None:
        self.events.append((round(self.clock.now(), 6), kind, what))

    def key_down(self, key: str, delay: float | None = None) -> None:
        self._note("key_down", key)
        self.clock.advance(delay if delay is not None else self.KEY_PRESS_DELAY)

    def key_up(self, key: str, delay: float | None = None) -> None:
        self._note("key_up", key)
        self.clock.advance(delay if delay is not None else self.KEY_PRESS_DELAY)

    def move_to(self, x: int, y: int) -> None:
        if self.mouse in self.raising:
            raise RuntimeError("device gone")
        self._note("move", f"{x},{y}")
        if self.mouse in self.moving:
            self.cursor = (x, y)

    def mouse_down(self, button: str, delay: float | None = None) -> None:
        self._note("button_down", button)
        self.clock.advance(delay or self.MOUSE_BUTTON_DELAY)

    def mouse_up(self, button: str, delay: float | None = None) -> None:
        self._note("button_up", button)
        self.clock.advance(delay or self.MOUSE_BUTTON_DELAY)

    def click(self, button: str = "left", clicks: int = 1, interval: float = 0.1) -> None:
        for _ in range(clicks):
            self.mouse_down(button)
            self.mouse_up(button)
            if clicks > 1:
                self.clock.advance(interval)

    def left_click(self, clicks: int = 1, interval: float = 0.1) -> None:
        self.click("left", clicks, interval)

    def right_click(self, clicks: int = 1, interval: float = 0.1) -> None:
        self.click("right", clicks, interval)

    def get_mouse(self) -> int:
        return self.mouse

    def get_keyboard(self) -> int:
        return self.keyboard

    def set_devices(self, keyboard: int | None = None, mouse: int | None = None) -> None:
        if mouse is not None:
            self._note("select_mouse", str(mouse))
            self.mouse = mouse

    def set_cursor(self, x: int, y: int) -> None:
        self._note("set_cursor", f"{x},{y}")
        self.cursor = (x, y)

    def key_state(self, vk: int) -> int:
        return DOWN if vk in self.down_vks else 0


class _Backend(InterceptionBackend):
    """The real backend class over the stand-in, with the cursor read from the stand-in too."""

    def __init__(self, driver: Driver) -> None:
        self._driver = driver
        super().__init__()

    def cursor_position(self) -> tuple[int, int]:
        return self._driver.cursor

    def set_cursor(self, x: int, y: int) -> None:
        self._driver.set_cursor(x, y)


class Side:
    """One of the two implementations, with its own stand-in driver, clock and printed lines."""

    def __init__(self, driver: Driver) -> None:
        self.driver = driver
        self.printed: list[str] = []


@pytest.fixture
def sides(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """``make(**driver_kwargs) -> (old, new, run)``; ``run(op, *args)`` does one call on both sides."""

    def make(**driver_kwargs: object):
        old, new = Side(Driver(**driver_kwargs)), Side(Driver(**driver_kwargs))  # type: ignore[arg-type]

        # the legacy side: its module globals are the stand-ins
        monkeypatch.setattr(legacy, "interception", old.driver)
        monkeypatch.setattr(legacy, "time", SimpleNamespace(sleep=old.driver.clock.advance))
        monkeypatch.setattr(legacy, "config", SimpleNamespace(cursor_owner=None))
        monkeypatch.setattr(legacy, "user32", SimpleNamespace(GetAsyncKeyState=old.driver.key_state))
        monkeypatch.setattr(legacy, "_cursor", lambda: old.driver.cursor)
        user32 = SimpleNamespace(SetCursorPos=old.driver.set_cursor)
        monkeypatch.setattr(legacy, "ctypes", SimpleNamespace(windll=SimpleNamespace(user32=user32)))
        monkeypatch.setattr(legacy, "_active_mobbing_keys", set())
        monkeypatch.setattr(legacy, "_suppress_count", 0)
        legacy.DEVICES_READY.set()

        # the new side: the adapter over the real backend class, on its own stand-in
        monkeypatch.setattr(driver_module, "_load_inputs", lambda: new.driver)
        monkeypatch.setattr(keystate, "_async_key_state", new.driver.key_state)
        monkeypatch.setattr(vkeys, "time", SimpleNamespace(sleep=new.driver.clock.advance))
        monkeypatch.setattr(vkeys, "_input", None)
        monkeypatch.setattr(vkeys, "_key_state", vkeys._key_state)
        monkeypatch.setattr(config, "cursor_owner", None, raising=False)
        monkeypatch.setattr(vkeys, "detected_vm", lambda: True)
        vkeys.DEVICES_READY.set()
        vkeys.use_backend(_Backend(new.driver), WindowsKeyState())

        def run(op: str, *args: object) -> tuple[object, object]:
            if op == "owner":
                legacy.config.cursor_owner = config.cursor_owner = args[0]
                return None, None
            if op == "windows_reports_down":
                vks = {KEYS[name].vk for name in args[0]}  # type: ignore[union-attr]
                old.driver.down_vks = new.driver.down_vks = vks
                return None, None
            capsys.readouterr()
            was = getattr(legacy, op)(*args)
            old.printed.append(capsys.readouterr().out)
            now = getattr(vkeys, op)(*args)
            new.printed.append(capsys.readouterr().out)
            return was, now

        return old, new, run

    return make


def _same(old: Side, new: Side) -> None:
    assert new.driver.events == old.driver.events
    assert new.printed == old.printed
    assert new.driver.clock.now() == pytest.approx(old.driver.clock.now(), abs=1e-6)


# --- keys ---------------------------------------------------------------------------------


def test_every_key_and_every_alias_reaches_the_driver_under_the_same_name_at_the_same_time(sides):
    old, new, run = sides()
    for name in (*KEYS, *ALIASES, "A", "Left", "PAGE UP", "F10", "Escape"):
        run("key_down", name)
        run("key_up", name)
    _same(old, new)
    assert len(old.driver.events) == 2 * (len(KEYS) + len(ALIASES) + 5)
    assert ("key_down", "pageup") in [event[1:] for event in old.driver.events]  # the driver's spelling
    assert old.driver.events[1][0] - old.driver.events[0][0] == pytest.approx(
        0.025
    )  # its wait is still there


@pytest.mark.parametrize("name", ["mouse1", "", " a", "ctrl+a", "f13", "page_up"])
def test_an_unknown_key_prints_the_same_line_and_sends_nothing(sides, name: str):
    old, new, run = sides()
    run("key_down", name)
    run("key_up", name)
    _same(old, new)
    assert old.driver.events == []
    assert old.printed == [f"Invalid keyboard input: '{name.lower()}'.\n"] * 2


def test_the_key_tables_are_the_same():
    assert {name: key.vk for name, key in KEYS.items()} == legacy.KEY_MAP == legacy._VK_MAP
    assert {name: key.driver_name for name, key in KEYS.items()} == {
        name: legacy._driver_key(name) for name in legacy.KEY_MAP
    }
    for alias in ALIASES:
        assert vkeys.canonical(alias) == legacy._normalize_key(alias)
    assert set(ALIASES) == set(legacy._KEY_ALIASES)
    assert list(vkeys.SWEEP_KEYS) == [
        "w", "a", "s", "d", "up", "down", "left", "right", "q", "e", "r", "t", "y", "u", "i", "o", "p",
        "f", "g", "h", "j", "k", "l", "z", "x", "c", "v", "b", "n", "m", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0",
    ]  # fmt: skip


# --- the mouse ----------------------------------------------------------------------------


def test_moves_and_clicks_are_sent_and_timed_alike(sides):
    old, new, run = sides()
    run("mouse_move_to", 640, 360)
    run("mouse_left_click")
    run("mouse_right_click", 1)
    run("mouse_left_click", 2)
    run("mouse_right_click", 3)
    _same(old, new)
    kinds = [event[1] for event in old.driver.events]
    assert kinds.count("button_down") == kinds.count("button_up") == 7
    assert old.driver.clock.now() - 50.0 == pytest.approx(14 * 0.03 + 5 * 0.1)


def test_calls_from_a_thread_that_does_not_own_the_mouse_are_dropped_alike(sides):
    old, new, run = sides()
    run("owner", OTHER_THREAD)
    for op, *args in (
        ("key_down", "a"),
        ("mouse_move_to", 1, 2),
        ("mouse_left_click",),
        ("mouse_right_click", 2),
        ("key_down", "nonsense"),
    ):
        run(op, *args)
    assert old.driver.events == new.driver.events == []
    assert old.printed == new.printed == [""] * 5  # not even the unknown key is mentioned
    run("key_up", "a")  # a key-up is never dropped
    run("owner", None)
    run("key_down", "a")
    _same(old, new)
    assert [event[1:] for event in old.driver.events] == [("key_up", "a"), ("key_down", "a")]


# --- mobbing keys -------------------------------------------------------------------------


def test_a_mobbing_key_is_held_lifted_and_pressed_again_alike(sides):
    old, new, run = sides()
    run("hold_mobbing_key", "x")
    assert run("release_all_mobbing_keys") == (True, True)  # a buff begins
    assert run("release_all_mobbing_keys") == (False, False)  # ... and a rune inside it
    run("restore_all_mobbing_keys")
    run("key_down", "left")
    run("key_up", "left")
    run("restore_all_mobbing_keys")  # the outermost: pressed again
    run("release_mobbing_key", "x")
    assert run("release_all_mobbing_keys") == (False, False)  # nothing held any more
    run("restore_all_mobbing_keys")
    _same(old, new)
    assert [event[1:] for event in old.driver.events] == [
        ("key_down", "x"), ("key_up", "x"), ("key_down", "left"), ("key_up", "left"), ("key_down", "x"), ("key_up", "x"),
    ]  # fmt: skip


def test_a_restore_without_a_release_presses_the_mobbing_key_again_on_both_sides(sides):
    old, new, run = sides()
    run("hold_mobbing_key", "x")
    run("restore_all_mobbing_keys")
    run("restore_all_mobbing_keys")
    _same(old, new)
    assert [event[1:] for event in old.driver.events] == [("key_down", "x")] * 3


def test_clearing_lets_the_mobbing_key_up_and_ends_any_suspension_alike(sides):
    old, new, run = sides()
    run("hold_mobbing_key", "x")
    run("release_all_mobbing_keys")
    run("clear_mobbing_keys")  # a stop, or a command book reload
    run("restore_all_mobbing_keys")  # the buff's own restore arrives afterwards: nothing to press
    run("hold_mobbing_key", "x")  # farming again
    run("release_all_mobbing_keys")
    run("restore_all_mobbing_keys")
    run("clear_mobbing_keys")
    _same(old, new)
    assert [event[1:] for event in old.driver.events] == [
        ("key_down", "x"), ("key_up", "x"), ("key_up", "x"), ("key_down", "x"), ("key_up", "x"), ("key_down", "x"), ("key_up", "x"),
    ]  # fmt: skip


def test_a_mobbing_key_asked_for_while_another_thread_owns_the_mouse_is_remembered_but_not_pressed(sides):
    old, new, run = sides()
    run("owner", OTHER_THREAD)
    run("hold_mobbing_key", "x")  # dropped by the owner rule, but the wish is kept
    run("release_all_mobbing_keys")
    run("restore_all_mobbing_keys")  # still not the owner: not pressed
    run("owner", None)
    run("release_all_mobbing_keys")
    run("restore_all_mobbing_keys")  # now it is
    _same(old, new)
    assert [event[1:] for event in old.driver.events] == [("key_up", "x"), ("key_up", "x"), ("key_down", "x")]


def test_two_mobbing_keys_are_lifted_and_pressed_again_in_the_same_time(sides):
    old, new, run = sides()
    run("hold_mobbing_key", "x")
    run("hold_mobbing_key", "c")
    for op in ("release_all_mobbing_keys", "restore_all_mobbing_keys", "clear_mobbing_keys"):
        before = len(old.driver.events), len(new.driver.events)
        run(op)
        burst_old, burst_new = old.driver.events[before[0] :], new.driver.events[before[1] :]
        # within one burst the order is a set's on both sides: the same two events, at the same two times
        assert sorted(event[1:] for event in burst_new) == sorted(event[1:] for event in burst_old), op
        assert [event[0] for event in burst_new] == [event[0] for event in burst_old], op
        assert len(burst_old) == 2, op
    assert new.driver.clock.now() == old.driver.clock.now()


# --- release all --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "down",
    [
        (),
        ("a",),
        ("left", "a", "1"),
        ("alt", "shift", "ctrl", "space", "enter", "tab"),
        ("z", "alt", "0", "f5", "up"),
        tuple(KEYS),
    ],
)
def test_release_all_lets_up_the_same_keys_and_prints_the_same(sides, down: tuple[str, ...]):
    old, new, run = sides()
    run("windows_reports_down", down)
    held_old, held_new = run("check_held_keys")
    assert held_new == held_old
    assert set(held_old) == set(down) & set(vkeys.SWEEP_KEYS)  # never the modifiers, space, enter or tab
    run("release_all_keys")
    _same(old, new)
    assert [event[2] for event in old.driver.events] == held_old


def test_release_all_leaves_the_mobbing_keys_wanted_on_both_sides(sides):
    old, new, run = sides()
    run("hold_mobbing_key", "x")
    run("windows_reports_down", ("x", "left"))
    run("release_all_keys")  # a menu is about to be used
    run("windows_reports_down", ())
    run("release_all_mobbing_keys")
    run("restore_all_mobbing_keys")  # ... and afterwards the mobbing key comes back
    _same(old, new)
    assert old.driver.events[-1][1:] == ("key_down", "x")


# --- many sequences -----------------------------------------------------------------------


def _random_ops(seed: int) -> list[tuple[object, ...]]:
    rng = random.Random(seed)
    step_keys = ("a", "left", "right", "up", "alt", "PageUp", "escape", "1", "nonsense")
    ops: list[tuple[object, ...]] = []
    for _ in range(60):
        kind = rng.choice(
            [
                "key_down",
                "key_up",
                "key_down",
                "key_up",
                "hold",
                "release",
                "suspend",
                "resume",
                "clear",
                "click",
                "move",
                "release_all",
                "owner",
                "down_set",
            ]
        )
        if kind in ("key_down", "key_up"):
            ops.append((kind, rng.choice(step_keys)))
        elif kind == "hold":
            ops.append(("hold_mobbing_key", "x"))
        elif kind == "release":
            ops.append(("release_mobbing_key", "x"))
        elif kind == "suspend":
            ops.append(("release_all_mobbing_keys",))
        elif kind == "resume":
            ops.append(("restore_all_mobbing_keys",))
        elif kind == "clear":
            ops.append(("clear_mobbing_keys",))
        elif kind == "click":
            ops.append((rng.choice(["mouse_left_click", "mouse_right_click"]), rng.choice([1, 1, 2])))
        elif kind == "move":
            ops.append(("mouse_move_to", rng.randrange(1366), rng.randrange(768)))
        elif kind == "release_all":
            ops.append(("release_all_keys",))
        elif kind == "owner":
            ops.append(("owner", rng.choice([None, None, OTHER_THREAD])))
        else:
            ops.append(
                (
                    "windows_reports_down",
                    tuple(rng.sample(["a", "left", "x", "alt", "1", "space"], rng.randrange(4))),
                )
            )
    return ops


@pytest.mark.parametrize("seed", range(150))
def test_any_sequence_of_calls_gives_the_same_events_times_prints_and_answers(sides, seed: int):
    old, new, run = sides()
    for op, *args in _random_ops(seed):
        was, now = run(op, *args)  # type: ignore[arg-type]
        assert now == was, (seed, op, args)
    _same(old, new)


# --- the key state and the machine ----------------------------------------------------------


def test_the_same_keys_are_reported_down(sides):
    old, new, run = sides()
    names = [*KEYS, "A", "F10", "escape", "pageup", "nonsense", ""]
    for held in ((), ("a",), ("f10", "esc", "page up"), tuple(KEYS)):
        run("windows_reports_down", held)
        assert [vkeys.is_pressed(name) for name in names] == [bool(legacy.is_pressed(name)) for name in names]
    assert vkeys.is_pressed("escape") is False  # an alias is not a name here, as in legacy


@pytest.mark.parametrize(
    "text",
    [
        "Microsoft Corporation / Virtual Machine",
        "VMware, Inc. / VMware20,1",
        "innotek GmbH / VirtualBox",
        "Hyper-V UEFI",
        "ASUS / ROG STRIX",
        "Dell Inc. / XPS",
        "",
        None,
    ],
)
def test_the_same_machines_are_taken_for_virtual(text: str | None):
    assert looks_virtual(text) is legacy._looks_virtual(text)


# --- the mouse self-test ------------------------------------------------------------------

SLOT_TABLES = {
    "the configured mouse works": (
        {10: "HID\\VMBUS10", 11: "HID\\VMBUS11", 14: "HID\\VID_045E&PID_0000"},
        {11},
        11,
    ),
    "another slot works, the configured one does not": ({10: "HID\\VMBUS10", 12: "HID\\VMBUS12"}, {12}, 10),
    "nothing works": ({10: "HID\\A", 11: "HID\\B"}, set(), 11),
    "two work": ({10: "HID\\A", 11: "HID\\B", 19: "HID\\C"}, {10, 11}, 11),
    "the configured slot has no hardware": ({12: "HID\\VMBUS12"}, {12}, 15),
    "hardware that reports no id is skipped": ({10: None, 11: "HID\\B", 13: ""}, {11}, 11),
    "a very long hardware id": ({11: "HID\\" + "X" * 100}, {11}, 11),
}


@pytest.mark.parametrize("name", sorted(SLOT_TABLES))
def test_the_self_test_tries_the_same_slots_says_the_same_and_puts_the_same_back(
    sides, monkeypatch, name: str
):
    hardware, moving, configured = SLOT_TABLES[name]
    old, new, _run = sides(hardware=hardware, moving=moving, mouse=configured)
    monkeypatch.setattr(
        vkeys.input_devices, "sleep", lambda seconds, abort, clock: new.driver.clock.advance(seconds)
    )
    old_lines: list[str] = []
    new_lines: list[str] = []
    was = legacy.mouse_selftest(old_lines.append)
    now = vkeys.mouse_selftest(new_lines.append)
    assert now is was
    assert new_lines[2:] == old_lines[2:]  # after the two lines about the machine and the timing profile
    assert new.driver.events == old.driver.events
    assert (
        (new.driver.mouse, new.driver.cursor)
        == (old.driver.mouse, old.driver.cursor)
        == (configured, (900, 500))
    )


def test_a_slot_whose_device_raises_is_reported_alike(sides, monkeypatch):
    old, new, _run = sides(hardware={10: "HID\\A", 11: "HID\\B"}, moving={11}, mouse=11)
    old.driver.raising = new.driver.raising = {10}
    monkeypatch.setattr(
        vkeys.input_devices, "sleep", lambda seconds, abort, clock: new.driver.clock.advance(seconds)
    )
    old_lines: list[str] = []
    new_lines: list[str] = []
    assert vkeys.mouse_selftest(new_lines.append) is legacy.mouse_selftest(old_lines.append) is True
    assert new_lines[2:] == old_lines[2:]
    assert "[Input] interception mouse 10 raised RuntimeError('device gone')" in old_lines


def test_off_a_virtual_machine_neither_side_touches_the_mouse(sides, monkeypatch):
    old, new, _run = sides(hardware={11: "HID\\B"})
    monkeypatch.setattr(legacy, "detected_vm", lambda: False)
    monkeypatch.setattr(vkeys, "detected_vm", lambda: False)
    assert legacy.mouse_selftest(lambda line: None) is None
    assert vkeys.mouse_selftest(lambda line: None) is None
    assert old.driver.events == new.driver.events == []
