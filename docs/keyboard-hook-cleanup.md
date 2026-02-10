# Keyboard Hook & Interception Driver Cleanup

## Problem Statement

On some PCs, all text input fields (Entry widgets) in the tkinter GUI become untypeable — the user can click buttons but cannot type any characters. The issue persists after the bot process exits and requires a full PC reboot to resolve.

## Context

- Affected files: `src/modules/gui.py`, `main.py`
- Related systems: Python `keyboard` library, `pyinterception` driver
- Severity: Critical — renders the bot unusable on affected PCs
- Trigger: Running the bot (especially on `feature/login-flow` branch) on certain PC/driver configurations

## Root Cause

Two system-level resources were not being cleaned up on exit:

### 1. `keyboard` library WH_KEYBOARD_LL hook

The Python `keyboard` library (v0.13.5) installs a **system-wide low-level keyboard hook** via `SetWindowsHookExW(WH_KEYBOARD_LL, ...)` when `kb.is_pressed()` is first called (in the Listener thread). This hook intercepts all keyboard events system-wide before they reach any window.

The library has a **known bug** in its atexit handler:

```python
# In keyboard/_winkeyboard.py
atexit.register(UnhookWindowsHookEx, keyboard_callback)  # BUG: passes callback, not hook handle
```

It passes the callback function pointer instead of the HHOOK handle, so the hook is **never actually unhooked** on process exit.

### 2. Interception driver kernel handles

The `pyinterception` package creates an `Interception()` instance at import time (`inputs.py` line 22), which opens kernel handles to all 20 device slots (10 keyboards + 10 mice) via `CreateFileA("\\\\.\\interceptionXX")`. These handles were never explicitly closed — the code relied on process exit to clean them up.

If the process crashes or is killed, these kernel handles may not be properly closed. The driver's filter state can persist for orphaned handles, causing the driver to intercept keystrokes for handles that no process is reading — effectively swallowing keyboard input.

### Why it only affects some PCs

The behavior depends on:
- Interception driver version and installation state
- Windows version and keyboard driver stack
- Other software interacting with the keyboard filter driver (anti-cheat, anti-virus)
- Whether the process exits cleanly vs crashes/is killed

## Solution

### Approach

Added explicit cleanup of both the `keyboard` hook and interception driver handles on all exit paths.

### Implementation

**`src/modules/gui.py`** — Added `_cleanup_system_hooks()` function:

```python
def _cleanup_system_hooks():
    """Clean up system-wide keyboard hooks and interception driver handles."""
    try:
        import keyboard
        keyboard.unhook_all()
    except Exception:
        pass
    
    try:
        import interception
        if hasattr(interception, 'inputs') and hasattr(interception.inputs, 'interception'):
            interception.inputs.interception._destroy_context()
    except Exception:
        pass
```

Called from:
1. `_quit_application()` — normal GUI exit
2. `atexit.register()` in `main.py` — crash/forced termination

### Files using `keyboard` module

| File | Usage |
|------|-------|
| `src/modules/listener.py` | `kb.is_pressed()` polling loop (triggers hook install) |
| `src/gui/interfaces.py` | `kb.read_key()` for keybinding capture |
| `src/modules/notifier.py` | `kb.is_pressed()` for alert dismissal |
| `src/common/vkeys.py` | `keyboard.is_pressed()` for key state scanning |

### Files using interception `set_filter()`

| File | Filter | Context |
|------|--------|---------|
| `pyinterception/src/interception/inputs.py` | Various | `capture_keyboard()`, `capture_mouse()`, `listen_to_*()` |
| `src/gui/settings/devices.py` | `FILTER_KEY_ALL` | Device detection popup |

All detection functions properly use `try/finally` with `_destroy_context()`. The fix addresses the **global** `Interception()` instance that lives for the process lifetime.

## Testing

1. Start the bot on the affected PC
2. Verify Entry fields are typeable
3. Close the bot normally (X button or tray quit)
4. Reopen the bot — Entry fields should still be typeable
5. Force-kill the bot (Task Manager) — Entry fields should still be typeable after restart

## Future Consideration

The `keyboard` library's `is_pressed()` uses a system-wide hook even though we only need to poll key state. A future optimization could replace it with `ctypes.windll.user32.GetAsyncKeyState(vk)`, which doesn't require any system-wide hook at all. This would eliminate the hook-related risk entirely.

## Related Issues

- Prior fix attempts (all ineffective, reverted): `state='normal'` on Entry widgets, `or ''` fallbacks, Canvas-level focus forwarding, Theme-level `<Button-1>` focus_set binding
- Related docs: `startup-optimizations.md` (init sequence)
