"""VM detection and the VM mouse self-test, as the legacy bot calls them.

The rules themselves are tested in packages/input and compared with the legacy code in
tests/parity/test_input_parity.py; here is what the adapter adds: what is logged, and
that nothing moves off a VM.
"""

import pytest
from maple_input.backend import FakeBackend

from src.common import vkeys, vm_detect


def test_the_machine_is_described_from_the_bios_strings_and_the_wmic_answer():
    line = vm_detect.describe()
    assert line.startswith('[VM] BIOS: ')
    assert 'wmic: ' in line and line.endswith(' timing')
    assert isinstance(vm_detect.detected_vm(), bool) and isinstance(vm_detect.is_vm_environment(), bool)


def test_selftest_logs_the_detection_and_skips_bare_metal(monkeypatch, fake_input):
    lines = []
    monkeypatch.setattr(vkeys, 'detected_vm', lambda: False)
    assert vkeys.mouse_selftest(log=lines.append) is None
    assert lines and lines[0].startswith('[VM] BIOS:')
    assert fake_input.sent() == []                       # nothing moved on bare metal


class _Mice(FakeBackend):
    """A VM with mice in slots 10 and 11; only the ``works`` slots move the cursor."""

    def __init__(self, works, configured=10):
        super().__init__()
        self.works, self.slot = works, configured
        self.cursor = (960, 540)

    def mouse_slot(self):
        return self.slot

    def select_mouse(self, slot):
        self.slot = slot

    def hardware_id(self, slot):
        return f'HID\\VMBUS{slot}' if slot in (10, 11) else None

    def move_to(self, x, y):
        if self.slot in self.works:
            self.cursor = (x, y)

    def set_cursor(self, x, y):
        self.cursor = (x, y)


@pytest.fixture
def on_a_vm(monkeypatch):
    def install(works):
        mice = _Mice(works)
        monkeypatch.setattr(vkeys, 'detected_vm', lambda: True)
        monkeypatch.setattr(vkeys.DEVICES_READY, 'wait', lambda timeout=None: True)
        monkeypatch.setattr(vkeys.input_devices, 'sleep', lambda seconds, abort, clock: None)
        monkeypatch.setattr(vkeys, '_input', vkeys._Input(mice, vkeys._key_state))
        return mice
    return install


def test_configured_mouse_that_moves_passes_and_is_restored(on_a_vm):
    mice = on_a_vm({10})
    assert vkeys.mouse_selftest(log=lambda line: None) is True
    assert mice.slot == 10 and mice.cursor == (960, 540)


def test_warns_and_names_the_device_that_works(on_a_vm):
    mice = on_a_vm({11})
    lines = []
    assert vkeys.mouse_selftest(log=lines.append) is False
    assert mice.slot == 10
    assert lines[-1].startswith('[!]') and '[11]' in lines[-1] and 'recalibrate' in lines[-1]
    assert '[Input] interception mouse 10 (configured) HID\\VMBUS10: does NOT move it' in lines
    assert '[Input] interception mouse 11 HID\\VMBUS11: moves the cursor' in lines


def test_mouse_always_goes_through_the_backend(fake_input):
    vkeys.mouse_move_to(5, 6)
    assert fake_input.sent() == [('move', '5,6')]


def test_a_self_test_that_cannot_run_says_so_and_counts_as_failed(monkeypatch):
    from maple_input.backend import InputBackendError

    class NoDriver:
        def mouse_slot(self):
            raise InputBackendError('the Interception driver is not usable')

    monkeypatch.setattr(vkeys, 'detected_vm', lambda: True)
    monkeypatch.setattr(vkeys.DEVICES_READY, 'wait', lambda timeout=None: True)
    monkeypatch.setattr(vkeys, '_input', vkeys._Input(NoDriver(), vkeys._key_state))
    lines = []
    assert vkeys.mouse_selftest(log=lines.append) is False
    assert lines[-1] == '[!] Interception mouse self-test could not run: the Interception driver is not usable'
