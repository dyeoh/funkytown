"""VM detection: BIOS strings decide what the machine is; the self-test runs on real VMs only."""

from src.common import vkeys, vm_detect


def test_hyperv_bios_strings_read_as_a_vm():
    assert vm_detect._looks_virtual('Microsoft Corporation / Virtual Machine')
    assert not vm_detect._looks_virtual('Micro-Star International Co., Ltd. / MS-7E62')
    assert not vm_detect._looks_virtual(None)


def test_selftest_logs_the_detection_and_skips_bare_metal(monkeypatch):
    lines = []
    monkeypatch.setattr(vkeys, 'detected_vm', lambda: False)
    monkeypatch.setattr(vkeys.interception, "move_to",
                        lambda *a: (_ for _ in ()).throw(AssertionError('moved on bare metal')))
    assert vkeys.mouse_selftest(log=lines.append) is None
    assert lines and lines[0].startswith('[VM] BIOS:')
