# Extended Key Scan Code Fix

## Problem Statement

Special keys (Delete, Insert, Home, End, Page Up, Page Down, PrintScreen, Windows keys, Right Ctrl, Right Alt) fail on some machines. These keys work inconsistently across bare-metal PCs, VMs, and different Interception driver versions.

## Context

- Affected files: `pyinterception/src/interception/inputs.py` (key_down/key_up)
- Affected files: `pyinterception/src/interception/_keycodes.py` (KEYBOARD_MAPPING)
- Severity: Critical — multiple command books bind skills to these keys
- Affected command books: Bishop (page up, page down, delete, home), Icelight (page up, page down, home, delete), WH (end, home, delete), Xbow (page up), Viper (page up, end), Shadower (end), Kanna (page up, end), DB (end)

## Root Cause

### Bug 1: Extended key scan codes never processed correctly

The `KEYBOARD_MAPPING` uses `+ 1024` as a convention to mark extended keys (keys that send the E0 prefix in the PS/2 protocol):

```python
"delete": 0xD3 + 1024,  # = 1235
"home":   0xC7 + 1024,  # = 1223
```

But `key_down()` and `key_up()` in `inputs.py` passed the raw value (including +1024) directly as the scan code, and never set the `KEY_E0` (0x02) state flag:

```python
# BEFORE (broken)
def key_down(key, delay=None, keyState=KeyState.KEY_DOWN):
    stroke = KeyStroke(KEYBOARD_MAPPING[key], keyState, 0)  # code=1235 for delete!
    interception.send(keyboard, stroke)
```

The Interception driver expects:
- `code`: raw PS/2 make scan code (0x00–0xFF range)
- `state`: `KEY_E0` (0x02) flag OR'd in for extended keys

Sending code=1235 is meaningless to the driver.

### Bug 2: Base values were break codes, not make codes

Even the values before `+ 1024` were **break codes** (make code | 0x80), not make codes:

| Key | Mapping Value | Value - 1024 | Correct Make Code |
|-----|--------------|-------------|-------------------|
| Delete | 0xD3 + 1024 | 0xD3 | **0x53** (0xD3 & 0x7F) |
| Insert | 0xD2 + 1024 | 0xD2 | **0x52** |
| Home | 0xC7 + 1024 | 0xC7 | **0x47** |
| End | 0xCF + 1024 | 0xCF | **0x4F** |
| Page Up | 0xC9 + 1024 | 0xC9 | **0x49** |
| Page Down | 0xD1 + 1024 | 0xD1 | **0x51** |

### Bug 3: Y/Z scan codes swapped (latent)

`"y": 0x2C` (Z's scan code) and `"z": 0x15` (Y's scan code) — QWERTZ layout values. Masked at runtime by `win32api.MapVirtualKey()` loop, but incorrect if that loop fails.

### Bug 4: Key name mismatches

`'caps lock'`, `'num lock'`, `'scroll lock'` (with spaces) in vkeys.py had no matching entries in KEYBOARD_MAPPING (which used `'capslock'`, `'numlock'`, `'scrolllock'`). Would cause `KeyError` if used.

### Bug 5: PrintScreen using wrong scan code

`"printscreen": 0xB7` — break code without the +1024 extended marker. Should be `0x37 + 1024`.

### Why it worked on some machines

- Some Interception driver versions silently mask the code to 8 bits, accidentally producing break codes that may partially work
- Without KEY_E0, extended keys hit numpad equivalents (Delete → Numpad Decimal, Home → Numpad 7, etc.) — some games treat these the same
- VMs re-map scan codes through the hypervisor, masking bugs differently

## Solution

### Approach

Fix `key_down()` and `key_up()` in `inputs.py` to properly handle the `+ 1024` extended key convention:
1. Detect if code >= 1024 (extended key marker present)
2. Strip the +1024 marker
3. Apply `& 0x7F` to convert break code to make code
4. OR in `KEY_E0` flag in the key state

Also fix `_keycodes.py`: correct Y/Z swap, add space-separated aliases for lock keys, fix PrintScreen.

### Implementation

**`inputs.py` — key_down/key_up:**
```python
def key_down(key, delay=None, keyState=KeyState.KEY_DOWN):
    code = KEYBOARD_MAPPING[key]
    if code >= 1024:
        code = (code - 1024) & 0x7F  # Strip extended marker, convert break→make code
        keyState = keyState | KeyState.KEY_E0
    stroke = KeyStroke(code, keyState, 0)
    interception.send(keyboard, stroke)
```

**`_keycodes.py` — fixes:**
- `"y": 0x15` (was 0x2C)
- `"z": 0x2C` (was 0x15)
- Added `"caps lock": 0x3A`, `"num lock": 0x45`, `"scroll lock": 0x46`
- Changed `"printscreen": 0x37 + 1024` (was 0xB7 without +1024)
- Removed duplicate entries, consolidated lock key definitions

### Scan Code Verification

All extended keys verified:

| Key | Raw Value | (raw-1024) & 0x7F | Expected | Status |
|-----|-----------|-------------------|----------|--------|
| insert | 0x04D2 | 0x52 | 0x52 | ✓ |
| home | 0x04C7 | 0x47 | 0x47 | ✓ |
| page up | 0x04C9 | 0x49 | 0x49 | ✓ |
| page down | 0x04D1 | 0x51 | 0x51 | ✓ |
| delete | 0x04D3 | 0x53 | 0x53 | ✓ |
| end | 0x04CF | 0x4F | 0x4F | ✓ |
| printscreen | 0x0437 | 0x37 | 0x37 | ✓ |

### Arrow keys unchanged

Arrow keys (up/down/left/right) continue to work as before — they don't use the +1024 convention. The E0 flag is passed explicitly by `vkeys.py` via the `keyState` parameter, which is the correct approach for these keys.

## Testing

1. Start bot with a command book that uses extended keys (e.g., Bishop with `delete`, `home`, `page up`, `page down`)
2. Verify skills bound to those keys fire correctly
3. Test on both bare-metal and VM environments
4. Check `logs/session.log` for any `Invalid keyboard input` messages

## Related Issues

- Affects multiple command books: bishop, icelight, wh, xbow, viper, shadower, kanna, db
- Related doc: `docs/movement-improvements.md` (key management)
- Related doc: `docs/mobbing-key-management.md` (key hold/release patterns)
