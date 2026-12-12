"""VM detection and the VM mouse self-test: probe each Interception mouse, pick the path."""

import pytest

from src.common import vkeys, vm_detect


def test_hyperv_bios_strings_read_as_a_vm():
    assert vm_detect._looks_virtual('Microsoft Corporation / Virtual Machine')
    assert not vm_detect._looks_virtual('Micro-Star International Co., Ltd. / MS-7E62')
    assert not vm_detect._looks_virtual(None)


def test_selftest_logs_the_detection_and_skips_bare_metal(monkeypatch):
    lines = []
    monkeypatch.setattr(vkeys, 'detected_vm', lambda: False)
    monkeypatch.setattr(vkeys.interception, 'move_to',
                        lambda *a: (_ for _ in ()).throw(AssertionError('moved on bare metal')))
    assert vkeys.mouse_selftest(log=lines.append) is None
    assert lines and lines[0].startswith('[VM] BIOS:')


@pytest.fixture
def fake_vm(monkeypatch):
    """A VM with mice in slots 10 and 11; only ``state['works']`` slots move the cursor."""
    state = {'mouse': 10, 'cursor': (960, 540), 'works': set(), 'configured': 10}
    monkeypatch.setattr(vkeys, 'detected_vm', lambda: True)
    monkeypatch.setattr(vkeys, 'MOUSE_SELFTEST_SETTLE_S', 0)
    monkeypatch.setattr(vkeys.DEVICES_READY, 'wait', lambda timeout=None: True)
    monkeypatch.setattr(vkeys, '_mouse_hwid', lambda slot: f'HID\VMBUS{slot}' if slot in (10, 11) else None)
    monkeypatch.setattr(vkeys, '_cursor', lambda: state['cursor'])
    monkeypatch.setattr(vkeys.ctypes.windll.user32, 'SetCursorPos', lambda x, y: state.update(cursor=(x, y)))

    def move_to(x, y):
        if state['mouse'] in state['works']:
            state['cursor'] = (x, y)

    monkeypatch.setattr(vkeys.interception, 'move_to', move_to)
    monkeypatch.setattr(vkeys, '_set_mouse', lambda slot: state.update(mouse=slot))
    monkeypatch.setattr(vkeys, '_get_mouse', lambda: state['configured'])
    return state


def test_configured_mouse_that_moves_passes_and_is_restored(fake_vm):
    fake_vm['works'] = {10}
    assert vkeys.mouse_selftest(log=lambda line: None) is True
    assert fake_vm['mouse'] == 10 and fake_vm['cursor'] == (960, 540)


def test_warns_and_names_the_device_that_works(fake_vm):
    fake_vm['works'] = {11}
    lines = []
    assert vkeys.mouse_selftest(log=lines.append) is False
    assert fake_vm['mouse'] == 10
    assert lines[-1].startswith('[!]') and '[11]' in lines[-1] and 'recalibrate' in lines[-1]


def test_mouse_always_goes_through_interception(monkeypatch):
    moves = []
    monkeypatch.setattr(vkeys.interception, 'move_to', lambda x, y: moves.append((x, y)))
    vkeys.mouse_move_to(5, 6)
    assert moves == [(5, 6)]
