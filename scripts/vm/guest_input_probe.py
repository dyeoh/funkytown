"""Find the Interception keyboard/mouse slots that actually reach Windows (run inside the VM).

Usage: python guest_input_probe.py OUT.json

Mouse slots 10-19: move relative through the slot, confirm with GetCursorPos.
Keyboard slots 0-9: hold F24 (unused by games) through the slot, confirm with
GetAsyncKeyState. Writes every slot's HWID and result; never types visible keys.
"""

import ctypes
import json
import sys
import time
from ctypes import wintypes

from interception import inputs

SETTLE_S = 0.25
MOVE_PX = 40
VK_F24 = 0x87
KEY_DOWN_MASK = 0x8000
KEYBOARD_SLOTS = range(10)
MOUSE_SLOTS = range(10, 20)

user32 = ctypes.windll.user32


def cursor() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def hwid(slot: int) -> str:
    try:
        raw = inputs._g_context.devices[slot].get_HWID()  # noqa: SLF001 - no public API
    except Exception:  # noqa: BLE001 - empty slots raise
        return ""
    return (raw or "").strip("\x00").strip()


def probe_mouse(slot: int, keyboard: int) -> bool:
    inputs.set_devices(keyboard=keyboard, mouse=slot)
    before = cursor()
    step = MOVE_PX if before[0] < 500 else -MOVE_PX  # noqa: PLR2004 - stay on screen
    inputs.move_relative(step, step)
    time.sleep(SETTLE_S)
    return cursor() != before


def probe_keyboard(slot: int, mouse: int) -> bool:
    inputs.set_devices(keyboard=slot, mouse=mouse)
    try:
        inputs.key_down("f24")
        time.sleep(SETTLE_S)
        return bool(user32.GetAsyncKeyState(VK_F24) & KEY_DOWN_MASK)
    finally:
        inputs.key_up("f24")


def main(out: str) -> int:
    result: dict[str, object] = {"driver_valid": bool(getattr(inputs._g_context, "valid", False))}  # noqa: SLF001
    slots = {i: hwid(i) for i in range(20)}
    result["slots"] = {str(i): h for i, h in slots.items() if h}
    original = (inputs.get_keyboard(), inputs.get_mouse())
    result["bot_default"] = {"keyboard": original[0], "mouse": original[1]}
    mice = [s for s in MOUSE_SLOTS if slots[s]]
    keyboards = [s for s in KEYBOARD_SLOTS if slots[s]]
    result["mouse_results"] = {str(s): probe_mouse(s, original[0]) for s in mice}
    working_mouse = next((s for s in mice if result["mouse_results"][str(s)]), None)  # type: ignore[index]
    result["keyboard_results"] = {str(s): probe_keyboard(s, working_mouse or original[1]) for s in keyboards}
    working_kb = next((s for s in keyboards if result["keyboard_results"][str(s)]), None)  # type: ignore[index]
    result["working"] = {"keyboard": working_kb, "mouse": working_mouse,
                         "keyboard_hwid": slots.get(working_kb, "") if working_kb is not None else "",
                         "mouse_hwid": slots.get(working_mouse, "") if working_mouse is not None else ""}
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
    return 0 if working_kb is not None and working_mouse is not None else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
