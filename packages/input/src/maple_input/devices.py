"""Which machine this is, and whether the selected mouse device really moves the cursor.

On a Hyper-V guest several Interception mouse slots have hardware behind
them and only some move the cursor. With the wrong one selected every click
goes nowhere and nothing reports an error. The self-test finds that out at
start-up: it tries each slot, says which ones move the cursor, and puts the
selected slot and the cursor back.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Protocol

from maple_core.logging import get_logger
from maple_core.timing import NEVER, SYSTEM_CLOCK, AbortToken, Clock, sleep

from .backend import InputBackendError
from .driver import MOUSE_SLOTS

log = get_logger(__name__)

VM_MARKERS = ("virtual", "hyper-v", "vmware", "virtualbox")
BIOS_KEY = r"HARDWARE\DESCRIPTION\System\BIOS"
BIOS_VALUES = ("SystemManufacturer", "SystemProductName")
NO_HARDWARE_ID = "no HWID"


def bios_strings() -> str | None:
    """``'Manufacturer / Product'`` from the registry, or None where it cannot be read."""
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, BIOS_KEY) as key:
            parts = [str(winreg.QueryValueEx(key, name)[0]).strip() for name in BIOS_VALUES]
    except OSError:
        return None
    return " / ".join(parts)


def looks_virtual(text: str | None) -> bool:
    """True if a BIOS or model string names a virtual machine."""
    if not text:
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in VM_MARKERS)


def is_virtual_machine() -> bool:
    """True when the BIOS strings say this machine is a virtual machine."""
    return looks_virtual(bios_strings())


class MouseDevices(Protocol):
    """What the self-test needs: the mouse slots and the cursor."""

    def mouse_slot(self) -> int:
        """The selected mouse slot."""
        ...

    def select_mouse(self, slot: int) -> None:
        """Select a mouse slot."""
        ...

    def hardware_id(self, slot: int) -> str | None:
        """The hardware id of a slot, or None if it is empty."""
        ...

    def move_to(self, x: int, y: int) -> None:
        """Move the cursor through the selected mouse."""
        ...

    def cursor_position(self) -> tuple[int, int]:
        """Where the cursor is."""
        ...

    def set_cursor(self, x: int, y: int) -> None:
        """Put the cursor somewhere without going through the mouse device."""
        ...


@dataclass(frozen=True, slots=True)
class SelfTestSettings:
    """How the self-test tries a slot."""

    points: tuple[tuple[int, int], ...] = ((300, 300), (420, 360))  # the cursor must land on each
    tolerance_px: int = 3
    settle_s: float = 0.1  # between a move and reading the cursor back


@dataclass(frozen=True, slots=True)
class SlotReport:
    """What the self-test found for one mouse slot."""

    slot: int
    hardware_id: str  # NO_HARDWARE_ID for the selected slot when it has none
    configured: bool  # it is the slot that was selected when the test began
    moves: bool  # moving through it put the cursor on every test point
    error: str  # the ``repr`` of what the driver raised, if it did


@dataclass(frozen=True, slots=True)
class SelfTestReport:
    """The outcome of a mouse self-test."""

    configured: int
    slots: tuple[SlotReport, ...]

    @property
    def ok(self) -> bool:
        """True if the selected mouse moves the cursor."""
        return any(report.configured and report.moves for report in self.slots)

    @property
    def working(self) -> tuple[int, ...]:
        """The slots that move the cursor."""
        return tuple(report.slot for report in self.slots if report.moves)


def mouse_selftest(
    devices: MouseDevices,
    *,
    virtual_machine: bool,
    settings: SelfTestSettings | None = None,
    clock: Clock = SYSTEM_CLOCK,
    abort: AbortToken = NEVER,
) -> SelfTestReport | None:
    """Try every mouse slot that has hardware; None off a virtual machine (a host's cursor is never moved).

    The selected slot and the cursor are put back however the test ends.
    Nothing else may send mouse events while it runs: selecting a slot
    redirects every mouse event of the process.
    """
    if not virtual_machine:
        return None
    settings = settings or SelfTestSettings()
    configured = devices.mouse_slot()
    start = devices.cursor_position()
    try:
        reports = _probe(devices, configured, settings, clock, abort)
    finally:
        try:
            devices.set_cursor(*start)
        except InputBackendError:  # never hide what ended the test
            log.warning("input.cursor_not_restored", x_px=start[0], y_px=start[1])
    report = SelfTestReport(configured, reports)
    if not report.ok:
        log.error("input.selftest_failed", configured_slot=configured, working_slots=list(report.working))
    return report


def _probe(
    devices: MouseDevices, configured: int, settings: SelfTestSettings, clock: Clock, abort: AbortToken
) -> tuple[SlotReport, ...]:
    reports: list[SlotReport] = []
    try:
        for slot in MOUSE_SLOTS:
            hardware_id = devices.hardware_id(slot)
            if hardware_id is None and slot != configured:  # the selected one is always tried
                continue
            moves, error = _lands(devices, slot, settings, clock, abort)
            report = SlotReport(slot, hardware_id or NO_HARDWARE_ID, slot == configured, moves, error)
            log.info(
                "input.selftest_slot",
                slot=slot,
                configured=report.configured,
                moves=moves,
                hardware_id=report.hardware_id,
            )
            reports.append(report)
    finally:
        devices.select_mouse(configured)
    return tuple(reports)


def _lands(
    devices: MouseDevices, slot: int, settings: SelfTestSettings, clock: Clock, abort: AbortToken
) -> tuple[bool, str]:
    """(True, '') when a move through mouse ``slot`` puts the cursor on every test point."""
    try:
        devices.select_mouse(slot)
        for x, y in settings.points:
            devices.move_to(x, y)
            sleep(settings.settle_s, abort, clock)
            got = devices.cursor_position()
            if abs(got[0] - x) > settings.tolerance_px or abs(got[1] - y) > settings.tolerance_px:
                return False, ""
    except InputBackendError as error:
        return False, repr(error.__cause__ or error)  # what the driver itself raised, if it was the driver
    return True, ""
