"""Virtual-machine detection, the mouse self-test and the driver backend on a stand-in for the driver package."""

from __future__ import annotations

import sys
import types

import pytest
from maple_core.timing import FakeClock
from maple_input import devices, driver
from maple_input.backend import InputBackendError
from maple_input.devices import NO_HARDWARE_ID, SelfTestSettings, looks_virtual, mouse_selftest
from maple_input.driver import InterceptionBackend
from maple_input.keys import resolve
from structlog.testing import capture_logs

# --- which machine ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Microsoft Corporation / Virtual Machine", True),  # Hyper-V
        ("VMware, Inc. / VMware20,1", True),
        ("innotek GmbH / VirtualBox", True),
        ("Microsoft Corporation / Hyper-V UEFI", True),
        ("ASUS / ROG STRIX B550-F GAMING", False),
        ("Dell Inc. / XPS 15 9520", False),
        ("", False),
        (None, False),
    ],
)
def test_a_virtual_machine_is_known_by_its_bios_strings(text: str | None, expected: bool):
    assert looks_virtual(text) is expected


def test_the_machine_is_what_its_bios_strings_say(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(devices, "bios_strings", lambda: "Microsoft Corporation / Virtual Machine")
    assert devices.is_virtual_machine() is True
    monkeypatch.setattr(devices, "bios_strings", lambda: None)  # unreadable: not taken for a VM
    assert devices.is_virtual_machine() is False


@pytest.mark.skipif(sys.platform != "win32", reason="the registry is a Windows thing")
def test_the_bios_strings_are_read_from_the_registry():
    text = devices.bios_strings()
    assert text is not None
    assert " / " in text


# --- the mouse self-test ------------------------------------------------------------------


class Mice:
    """Mouse slots a test describes: which have hardware and which of them move the cursor."""

    def __init__(
        self, hardware: dict[int, str], moving: set[int], selected: int, raising: set[int] | None = None
    ) -> None:
        self.hardware, self.moving, self.selected = hardware, moving, selected
        self.raising = raising or set()
        self.cursor = (900, 500)
        self.selections: list[int] = []
        self.restored_to: tuple[int, int] | None = None

    def mouse_slot(self) -> int:
        return self.selected

    def select_mouse(self, slot: int) -> None:
        self.selected = slot
        self.selections.append(slot)

    def hardware_id(self, slot: int) -> str | None:
        return self.hardware.get(slot)

    def move_to(self, x: int, y: int) -> None:
        if self.selected in self.raising:
            raise InputBackendError("device gone")
        if self.selected in self.moving:
            self.cursor = (x, y)

    def cursor_position(self) -> tuple[int, int]:
        return self.cursor

    def set_cursor(self, x: int, y: int) -> None:
        self.cursor = self.restored_to = (x, y)


def test_off_a_virtual_machine_the_cursor_is_never_touched():
    mice = Mice({11: "HID\\VID_046D"}, {11}, selected=11)
    assert mouse_selftest(mice, virtual_machine=False) is None
    assert mice.selections == []
    assert mice.cursor == (900, 500)


def test_every_slot_with_hardware_is_tried_and_the_selected_one_and_the_cursor_are_put_back():
    mice = Mice({10: "HID\\VMBUS10", 11: "HID\\VMBUS11", 14: "HID\\OTHER"}, moving={11}, selected=11)
    clock = FakeClock()
    with capture_logs() as logs:
        report = mouse_selftest(mice, virtual_machine=True, clock=clock)
    assert report is not None
    assert report.ok is True
    assert (report.configured, report.working) == (11, (11,))
    assert [(slot.slot, slot.moves, slot.configured) for slot in report.slots] == [
        (10, False, False),
        (11, True, True),
        (14, False, False),
    ]
    assert mice.selections == [10, 11, 14, 11]  # tried in order, then the selected one again
    assert mice.restored_to == (900, 500)
    assert clock.now() == pytest.approx(0.1 + 0.2 + 0.1)  # one point for a dead slot, both for a working one
    assert [entry["event"] for entry in logs] == ["input.selftest_slot"] * 3


def test_a_selected_mouse_that_does_not_move_the_cursor_fails_the_test_and_names_those_that_do():
    mice = Mice({10: "HID\\VMBUS10", 12: "HID\\VMBUS12"}, moving={12}, selected=10)
    with capture_logs() as logs:
        report = mouse_selftest(mice, virtual_machine=True, clock=FakeClock())
    assert report is not None
    assert report.ok is False
    assert report.working == (12,)
    assert mice.selected == 10  # put back, even though it is the wrong one: the caller decides
    failed = [entry for entry in logs if entry["event"] == "input.selftest_failed"]
    assert failed == [
        {"event": "input.selftest_failed", "configured_slot": 10, "working_slots": [12], "log_level": "error"}
    ]


def test_the_selected_slot_is_tried_even_without_hardware():
    mice = Mice({12: "HID\\VMBUS12"}, moving={12}, selected=15)
    report = mouse_selftest(mice, virtual_machine=True, clock=FakeClock())
    assert report is not None
    assert [(slot.slot, slot.hardware_id) for slot in report.slots] == [(12, "HID\\VMBUS12"), (15, NO_HARDWARE_ID)]
    assert report.ok is False


def test_a_slot_that_raises_does_not_move_and_does_not_end_the_test():
    mice = Mice({10: "HID\\A", 11: "HID\\B"}, moving={11}, selected=11, raising={10})
    report = mouse_selftest(mice, virtual_machine=True, clock=FakeClock())
    assert report is not None
    assert [(slot.slot, slot.moves, slot.error) for slot in report.slots] == [
        (10, False, "InputBackendError('device gone')"),
        (11, True, ""),
    ]
    assert report.ok is True


def test_a_slot_that_cannot_be_selected_is_reported_and_the_others_are_still_tried():
    class Unselectable(Mice):
        def select_mouse(self, slot: int) -> None:
            if slot == 10:
                raise InputBackendError("slot refused")
            super().select_mouse(slot)

    mice = Unselectable({10: "HID\\A", 11: "HID\\B"}, moving={11}, selected=11)
    report = mouse_selftest(mice, virtual_machine=True, clock=FakeClock())
    assert report is not None
    assert [(slot.slot, slot.moves) for slot in report.slots] == [(10, False), (11, True)]
    assert "slot refused" in report.slots[0].error
    assert report.ok is True
    assert mice.selected == 11


def test_a_cursor_that_cannot_be_put_back_is_logged_and_does_not_hide_the_result():
    class NoDesktop(Mice):
        def set_cursor(self, x: int, y: int) -> None:
            raise InputBackendError("no desktop")

    with capture_logs() as logs:
        report = mouse_selftest(NoDesktop({11: "HID\\B"}, {11}, 11), virtual_machine=True, clock=FakeClock())
    assert report is not None
    assert report.ok is True
    assert "input.cursor_not_restored" in [entry["event"] for entry in logs]


def test_a_cursor_within_the_tolerance_counts_as_landed():
    class Drifting(Mice):
        def move_to(self, x: int, y: int) -> None:
            self.cursor = (x + 3, y - 3)

    assert mouse_selftest(Drifting({11: "a"}, set(), 11), virtual_machine=True, clock=FakeClock()).ok  # type: ignore[union-attr]
    tight = SelfTestSettings(tolerance_px=2)
    report = mouse_selftest(Drifting({11: "a"}, set(), 11), virtual_machine=True, settings=tight, clock=FakeClock())
    assert report is not None
    assert not report.ok


def test_the_slot_and_the_cursor_are_put_back_when_the_test_itself_breaks():
    class Broken(Mice):
        def hardware_id(self, slot: int) -> str | None:
            if slot == 13:
                raise RuntimeError("unexpected")
            return super().hardware_id(slot)

    mice = Broken({10: "a", 12: "b"}, moving={12}, selected=12)
    with pytest.raises(RuntimeError, match="unexpected"):
        mouse_selftest(mice, virtual_machine=True, clock=FakeClock())
    assert mice.selected == 12
    assert mice.restored_to == (900, 500)


# --- the driver backend, on a stand-in for the driver package -------------------------------


class Inputs:
    """What ``interception.inputs`` offers, recording instead of sending."""

    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.mouse, self.keyboard = 11, 1
        self.raising: Exception | None = None
        self._g_context = types.SimpleNamespace(
            devices={
                11: types.SimpleNamespace(get_HWID=lambda: "HID\\VMBUS11\x00\x00"),
                12: types.SimpleNamespace(get_HWID=lambda: None),
            }
        )

    def _note(self, *call: object) -> None:
        if self.raising is not None:
            raise self.raising
        self.calls.append(call)

    def key_down(self, key: str, delay: float | None = None) -> None:
        self._note("key_down", key, delay)

    def key_up(self, key: str, delay: float | None = None) -> None:
        self._note("key_up", key, delay)

    def move_to(self, x: int, y: int) -> None:
        self._note("move_to", x, y)

    def mouse_down(self, button: str, delay: float | None = None) -> None:
        self._note("mouse_down", button, delay)

    def mouse_up(self, button: str, delay: float | None = None) -> None:
        self._note("mouse_up", button, delay)

    def get_mouse(self) -> int:
        return self.mouse

    def get_keyboard(self) -> int:
        return self.keyboard

    def set_devices(self, keyboard: int | None = None, mouse: int | None = None) -> None:
        self._note("set_devices", keyboard, mouse)
        self.mouse = mouse if mouse is not None else self.mouse
        self.keyboard = keyboard if keyboard is not None else self.keyboard


@pytest.fixture
def inputs(monkeypatch: pytest.MonkeyPatch) -> Inputs:
    stand_in = Inputs()
    monkeypatch.setattr(driver, "_load_inputs", lambda: stand_in)
    return stand_in


def test_keys_go_to_the_driver_under_its_own_names_and_without_its_wait(inputs: Inputs):
    backend = InterceptionBackend()
    backend.key_down(resolve("page up"))
    backend.key_up(resolve("page up"))
    backend.key_down(resolve("a"))
    assert inputs.calls == [("key_down", "pageup", 0), ("key_up", "pageup", 0), ("key_down", "a", 0)]
    assert backend.name == "interception"


def test_mouse_events_go_out_with_the_shortest_wait_the_package_accepts(inputs: Inputs):
    backend = InterceptionBackend()
    backend.move_to(300, 200)
    backend.button_down("left")
    backend.button_up("right")
    assert inputs.calls == [("move_to", 300, 200), ("mouse_down", "left", 1e-9), ("mouse_up", "right", 1e-9)]
    assert all(call[2] for call in inputs.calls[1:])  # 0 would be replaced by the package's 30 ms


def test_the_device_slots_are_read_selected_and_named(inputs: Inputs):
    backend = InterceptionBackend()
    assert (backend.mouse_slot(), backend.keyboard_slot()) == (11, 1)
    backend.select_mouse(12)
    backend.select_keyboard(2)
    assert (backend.mouse_slot(), backend.keyboard_slot()) == (12, 2)
    assert inputs.calls == [("set_devices", None, 12), ("set_devices", 2, None)]
    assert backend.hardware_id(11) == "HID\\VMBUS11"
    assert backend.hardware_id(12) is None  # hardware that reports no id
    assert backend.hardware_id(15) is None  # an empty slot


def test_whatever_the_driver_raises_is_an_input_backend_error(inputs: Inputs):
    backend = InterceptionBackend()
    inputs.raising = LookupError("unknown key")
    with pytest.raises(InputBackendError, match="key_down failed"):
        backend.key_down(resolve("a"))
    with pytest.raises(InputBackendError, match="move_to failed"):
        backend.move_to(1, 2)


def _package(inputs_module: object) -> types.ModuleType:
    package = types.ModuleType("interception")
    package.inputs = inputs_module  # type: ignore[attr-defined]
    return package


def test_the_driver_package_is_checked_when_the_backend_is_made(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(driver.sys, "platform", "win32")
    good = Inputs()
    monkeypatch.setitem(sys.modules, "interception", _package(good))
    assert driver._load_inputs() is good

    class NoWaitArgument(Inputs):
        def key_down(self, key: str) -> None:  # type: ignore[override]
            raise AssertionError("never called")

    monkeypatch.setitem(sys.modules, "interception", _package(NoWaitArgument()))
    with pytest.raises(InputBackendError, match="too old"):
        driver._load_inputs()

    class NoDriver(Inputs):
        def get_mouse(self) -> int:
            raise RuntimeError("DriverNotFoundError")

    monkeypatch.setitem(sys.modules, "interception", _package(NoDriver()))
    with pytest.raises(InputBackendError, match="not usable"):
        driver._load_inputs()

    monkeypatch.setitem(sys.modules, "interception", None)  # not installed: the import fails
    with pytest.raises(InputBackendError, match="not installed"):
        driver._load_inputs()


def test_off_windows_the_backend_says_so(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(driver.sys, "platform", "linux")
    with pytest.raises(InputBackendError, match="needs Windows"):
        InterceptionBackend()


def test_a_desktop_that_will_not_give_the_cursor_position_is_an_error_not_a_made_up_place(
    inputs: Inputs, monkeypatch: pytest.MonkeyPatch
):
    refusing = types.SimpleNamespace(GetCursorPos=lambda point: 0, SetCursorPos=lambda x, y: 0)
    monkeypatch.setattr(driver, "_user32", lambda: refusing)
    backend = InterceptionBackend()
    if sys.platform == "win32":  # the point structure is a Windows type
        with pytest.raises(InputBackendError, match="no interactive desktop"):
            backend.cursor_position()
    with pytest.raises(InputBackendError, match="no interactive desktop"):
        backend.set_cursor(10, 10)


@pytest.mark.skipif(sys.platform != "win32", reason="reads the real cursor")
def test_the_cursor_position_is_read_from_windows(inputs: Inputs):
    x, y = InterceptionBackend().cursor_position()  # reads only: nothing is moved
    assert isinstance(x, int)
    assert isinstance(y, int)


# --- the real driver package's key table ----------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="interception-python is installed on Windows only")
def test_the_driver_package_knows_every_key_under_our_name_for_it_with_the_same_code():
    from interception import _keycodes  # noqa: PLC2701 (driver key table has no public name; read only)
    from maple_input.keys import known_keys

    for key in known_keys():
        info = _keycodes.get_key_information(key.driver_name)
        assert info.vk_code == key.vk, key.name
    # 'page up' reached the driver under that name once; it calls the key 'pageup' and raised.
    assert _keycodes.get_key_information(resolve("page up").driver_name).is_extended
    assert _keycodes.get_key_information(resolve("pagedown").driver_name).is_extended
