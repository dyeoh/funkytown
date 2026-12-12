"""
Device Settings Panel and Calibration Popup.

Provides:
- DeviceCalibrationPopup: Modal popup for interactive keyboard/mouse detection
- DeviceSettings: Settings panel with device IDs, recalibrate, freeze toggle
- show_startup_calibration(): Triggers calibration popup on startup if not frozen
"""

import json
import os
import threading
import tkinter as tk

from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme

try:
    import interception
except ImportError:
    interception = None

# Config file path
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DEVICE_CONFIG_FILE = os.path.join(_PROJECT_ROOT, '.settings', 'devices.json')


# ---------------------------------------------------------------------------
# Config Persistence
# ---------------------------------------------------------------------------

def load_saved_devices():
    """Load previously saved device config."""
    try:
        if os.path.exists(DEVICE_CONFIG_FILE):
            with open(DEVICE_CONFIG_FILE) as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def save_devices(keyboard_id: int, mouse_id: int, frozen: bool = None,
                  keyboard_hwid: str = None, mouse_hwid: str = None):
    """Save device IDs, freeze state, and optional HWIDs to config file."""
    os.makedirs(os.path.dirname(DEVICE_CONFIG_FILE), exist_ok=True)
    existing = load_saved_devices()
    if frozen is None:
        frozen = existing.get('frozen', False)
    data = {'keyboard_id': keyboard_id, 'mouse_id': mouse_id, 'frozen': frozen}
    if keyboard_hwid:
        data['keyboard_hwid'] = keyboard_hwid
    if mouse_hwid:
        data['mouse_hwid'] = mouse_hwid
    with open(DEVICE_CONFIG_FILE, 'w') as f:
        json.dump(data, f)


def is_frozen() -> bool:
    """Check if device settings are frozen (skip calibration on startup)."""
    return load_saved_devices().get('frozen', False)


# ---------------------------------------------------------------------------
# Interception API helpers
# ---------------------------------------------------------------------------
# The installed interception-python package (pyproject.toml git dependency)
# has no INTERCEPTION_INSTALLED flag, no free get_HWID(id) function, and no
# plain keyboard/mouse module attributes - the real API is get_keyboard()/
# get_mouse()/set_devices(), and HWID lookup is an instance method on
# _g_context.devices[id]. _g_context is private-but-accessible; there's no
# public equivalent, so this reaches into it deliberately (documented here
# rather than treated as a public contract).

def _driver_installed() -> bool:
    """Check if the Interception driver context initialized successfully."""
    try:
        return bool(interception.inputs._g_context.valid)
    except Exception:
        return False


def _get_hwid(device_id: int) -> str | None:
    """Get the raw hardware ID for a device index, or None if unavailable."""
    try:
        return interception.inputs._g_context.devices[device_id].get_HWID()
    except Exception:
        return None


def _normalize_hwid(raw_hwid) -> str:
    """Normalize a raw HWID string for stable comparison/storage."""
    if not raw_hwid:
        return ''
    return raw_hwid.strip('\x00').strip()


def _verify_or_rescan(expected_id: int, expected_hwid: str, start: int, end: int, label: str) -> int:
    """Verify expected_id still has the expected hardware; rescan [start, end) if not."""
    if not expected_hwid:
        return expected_id
    if _normalize_hwid(_get_hwid(expected_id)) == expected_hwid:
        return expected_id
    for candidate in range(start, end):
        if _normalize_hwid(_get_hwid(candidate)) == expected_hwid:
            _safe_print(f'[~] {label.capitalize()} device shifted: {expected_id} -> {candidate}')
            return candidate
    _safe_print(f'[!] Could not find {label} device with matching hardware ID -- keeping {expected_id}')
    return expected_id


def _auto_detect_devices_quick() -> tuple[int, int]:
    """Non-interactive HWID-presence scan: first responsive device in each range."""
    kb_id, ms_id = 1, 11
    for candidate in range(0, 10):
        if _get_hwid(candidate):
            kb_id = candidate
            break
    for candidate in range(10, 20):
        if _get_hwid(candidate):
            ms_id = candidate
            break
    return kb_id, ms_id


def set_frozen(frozen: bool):
    """Set frozen state, saving current device IDs and HWIDs."""
    keyboard_hwid = None
    mouse_hwid = None
    try:
        keyboard_id = interception.inputs.get_keyboard()
        mouse_id = interception.inputs.get_mouse()
        if frozen and _driver_installed():
            keyboard_hwid = _normalize_hwid(_get_hwid(keyboard_id))
            mouse_hwid = _normalize_hwid(_get_hwid(mouse_id))
    except Exception:
        existing = load_saved_devices()
        keyboard_id = existing.get('keyboard_id', 1)
        mouse_id = existing.get('mouse_id', 11)
    save_devices(keyboard_id, mouse_id, frozen=frozen,
                 keyboard_hwid=keyboard_hwid, mouse_hwid=mouse_hwid)


def _apply_frozen_devices():
    """Apply saved device IDs from project-tree config to interception globals.

    pyinterception's initialize_devices() uses __file__-based path resolution
    which fails when installed as an egg outside the project. This function
    loads from the known project-tree config and applies the IDs directly.

    When HWIDs are stored, verifies the saved device IDs still correspond
    to the same hardware. If a mismatch is found (e.g. device IDs shifted
    across a VM reboot), rescans for the correct device and persists the
    updated mapping.
    """
    saved = load_saved_devices()
    keyboard_id = saved.get('keyboard_id')
    mouse_id = saved.get('mouse_id')

    if keyboard_id is None or mouse_id is None:
        print('[!] Frozen config missing device IDs -- using current values')
        return

    try:
        old_kb = interception.inputs.get_keyboard()
        old_mouse = interception.inputs.get_mouse()

        keyboard_id = int(keyboard_id)
        mouse_id = int(mouse_id)

        # HWID verification — rescan if saved IDs no longer match
        remapped = False
        if _driver_installed():
            kb_hwid = saved.get('keyboard_hwid', '')
            ms_hwid = saved.get('mouse_hwid', '')
            if kb_hwid or ms_hwid:
                new_kb = _verify_or_rescan(
                    keyboard_id, kb_hwid, start=0, end=10, label='keyboard')
                new_ms = _verify_or_rescan(
                    mouse_id, ms_hwid, start=10, end=20, label='mouse')
                remapped = (new_kb != keyboard_id or new_ms != mouse_id)
                keyboard_id = new_kb
                mouse_id = new_ms

        interception.inputs.set_devices(keyboard=keyboard_id, mouse=mouse_id)

        # Persist remapped IDs so next restart is clean
        if remapped:
            new_kb_hwid = _normalize_hwid(_get_hwid(keyboard_id))
            new_ms_hwid = _normalize_hwid(_get_hwid(mouse_id))
            save_devices(keyboard_id, mouse_id, frozen=True,
                         keyboard_hwid=new_kb_hwid, mouse_hwid=new_ms_hwid)
            _safe_print('[+] Persisted remapped device IDs')

        _safe_print(f'[+] Applied frozen devices: keyboard={keyboard_id} (was {old_kb}), '
                    f'mouse={mouse_id} (was {old_mouse})')
    except Exception as e:
        print(f'[!] Failed to apply frozen devices: {e}')


# ---------------------------------------------------------------------------
# Calibration Popup
# ---------------------------------------------------------------------------

class DeviceCalibrationPopup:
    """
    Modal popup for interactive keyboard/mouse calibration.

    Prompts the user to press a key (keyboard) or move the mouse
    to detect the correct Interception device ID. Auto-advances
    between steps and closes on completion.

    Args:
        root: Parent Tk root window
        device_type: 'keyboard', 'mouse', or 'both'
        on_complete: Callback when calibration finishes (detected or skipped)
    """

    POPUP_MIN_WIDTH = 420
    POLL_MS = 500
    ANIM_MS = 400
    SUCCESS_DELAY_MS = 1500
    ANIM_FRAMES = ['\u25cf  \u25cb  \u25cb', '\u25cb  \u25cf  \u25cb', '\u25cb  \u25cb  \u25cf']

    _STEP_CONFIG = {
        'keyboard': ('\u2328', 'Keyboard Detection',
                     'Press any key on your keyboard\nto detect the correct device.'),
        'mouse':    ('\U0001f5b1', 'Mouse Detection',
                     'Move your mouse\nto detect the correct device.'),
    }

    def __init__(self, root, device_type='both', on_complete=None):
        self._root = root
        self._device_type = device_type
        self._on_complete = on_complete
        self._cancel = threading.Event()
        self._anim_frame = 0
        self._anim_id = None
        self._closed = False
        self._shown = False

        self._build_popup()

        # Start first detection step
        first_step = 'keyboard' if device_type in ('keyboard', 'both') else 'mouse'
        self._show_detection_step(first_step)

    def _build_popup(self):
        """Build the popup window with custom title bar."""
        self._popup = tk.Toplevel(self._root)
        self._popup.withdraw()
        self._popup.overrideredirect(True)
        self._popup.configure(bg=Theme.COLORS['bg'])
        self._popup.protocol('WM_DELETE_WINDOW', self._skip)

        # Custom title bar
        title_bar = tk.Frame(self._popup, bg=Theme.COLORS['bg_secondary'], height=32)
        title_bar.pack(fill='x')
        title_bar.pack_propagate(False)

        tk.Label(
            title_bar, text='  Device Calibration',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            anchor='w'
        ).pack(side='left', fill='x', expand=True)

        close_btn = tk.Label(
            title_bar, text='\u2715', width=4,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default']
        )
        close_btn.pack(side='right')
        close_btn.bind('<Enter>', lambda e: close_btn.config(bg=Theme.COLORS['error']))
        close_btn.bind('<Leave>', lambda e: close_btn.config(bg=Theme.COLORS['bg_secondary']))
        close_btn.bind('<Button-1>', lambda e: self._skip())

        # Draggable title bar
        title_bar.bind('<Button-1>', self._start_drag)
        title_bar.bind('<B1-Motion>', self._do_drag)

        # Border line
        tk.Frame(self._popup, bg=Theme.COLORS['border'], height=1).pack(fill='x')

        # Content area (replaced per step)
        self._content = tk.Frame(self._popup, bg=Theme.COLORS['bg'])
        self._content.pack(fill='both', expand=True, padx=20, pady=20)

        # Bottom button area
        self._bottom = tk.Frame(self._popup, bg=Theme.COLORS['bg'])
        self._bottom.pack(fill='x', padx=20, pady=(0, 15))

        self._skip_btn = tk.Button(
            self._bottom, text='Skip',
            command=self._skip,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0, padx=20, pady=6,
            font=Theme.FONTS['default']
        )
        self._skip_btn.pack()

        # Size/position set by _update_popup_geometry() after step content is built

        # Modal behavior
        self._popup.transient(self._root)
        self._popup.grab_set()
        self._popup.focus_force()
        self._popup.lift()

    def _start_drag(self, event):
        self._drag_x = event.x
        self._drag_y = event.y

    def _do_drag(self, event):
        x = self._popup.winfo_x() + event.x - self._drag_x
        y = self._popup.winfo_y() + event.y - self._drag_y
        self._popup.geometry(f'+{x}+{y}')

    def _update_popup_geometry(self):
        """Auto-size popup to fit content and center on parent window."""
        self._popup.update_idletasks()
        width = max(self.POPUP_MIN_WIDTH, self._popup.winfo_reqwidth())
        height = self._popup.winfo_reqheight()
        parent_x = self._root.winfo_rootx()
        parent_y = self._root.winfo_rooty()
        parent_w = self._root.winfo_width()
        parent_h = self._root.winfo_height()
        x = parent_x + (parent_w - width) // 2
        y = parent_y + (parent_h - height) // 2
        screen_w = self._popup.winfo_screenwidth()
        screen_h = self._popup.winfo_screenheight()
        x = max(0, min(x, screen_w - width))
        y = max(0, min(y, screen_h - height))
        self._popup.geometry(f'{width}x{height}+{x}+{y}')
        if not self._shown:
            self._popup.deiconify()
            self._shown = True
        self._popup.attributes('-topmost', True)

    def _clear_content(self):
        """Clear the content area for a new step."""
        for widget in self._content.winfo_children():
            widget.destroy()
        if self._anim_id:
            self._popup.after_cancel(self._anim_id)
            self._anim_id = None

    # ---- Step UIs ----

    def _show_detection_step(self, device_type):
        """Show detection UI for keyboard or mouse and start detection thread."""
        icon, title, instruction = self._STEP_CONFIG[device_type]
        self._clear_content()

        tk.Label(
            self._content, text=icon,
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['accent'],
            font=Theme.FONTS['icon']
        ).pack(pady=(10, 5))

        tk.Label(
            self._content, text=title,
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['heading']
        ).pack()

        tk.Label(
            self._content, text=instruction,
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['default'],
            justify='center'
        ).pack(pady=(15, 20))

        self._anim_var = tk.StringVar(value=self.ANIM_FRAMES[0])
        self._anim_frame = 0

        anim_row = tk.Frame(self._content, bg=Theme.COLORS['bg'])
        anim_row.pack()

        tk.Label(
            anim_row, textvariable=self._anim_var,
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['accent'],
            font=Theme.FONTS['subheading']
        ).pack(side='left', padx=(0, 8))

        tk.Label(
            anim_row, text='Listening for input\u2026',
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small']
        ).pack(side='left')

        self._update_popup_geometry()
        self._start_animation()
        self._start_detection(device_type)

    def _show_success(self):
        """Show success screen with detected device IDs."""
        self._clear_content()

        # Replace skip button with Done
        for w in self._bottom.winfo_children():
            w.destroy()

        tk.Label(
            self._content, text='\u2713',
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['success'],
            font=Theme.FONTS['icon']
        ).pack(pady=(10, 5))

        tk.Label(
            self._content, text='Devices Configured',
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['heading']
        ).pack(pady=(0, 15))

        # Device ID summary
        try:
            kb_id = interception.inputs.get_keyboard()
            mouse_id = interception.inputs.get_mouse()
        except Exception:
            kb_id = '?'
            mouse_id = '?'

        info_frame = tk.Frame(self._content, bg=Theme.COLORS['bg_secondary'], padx=15, pady=10)
        info_frame.pack(fill='x')

        tk.Label(
            info_frame, text=f'Keyboard:   Device {kb_id}',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'], anchor='w'
        ).pack(fill='x')

        tk.Label(
            info_frame, text=f'Mouse:       Device {mouse_id}',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'], anchor='w'
        ).pack(fill='x')

        tk.Label(
            self._content, text='Settings saved successfully.',
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small']
        ).pack(pady=(10, 0))

        tk.Button(
            self._bottom, text='Done',
            command=self._close,
            bg=Theme.COLORS['accent'],
            fg=Theme.COLORS['bg'],
            activebackground=Theme.COLORS['accent_hover'],
            activeforeground=Theme.COLORS['bg'],
            borderwidth=0, padx=20, pady=6,
            font=Theme.FONTS['default']
        ).pack()

        self._update_popup_geometry()

        # Auto-close after delay
        self._popup.after(self.SUCCESS_DELAY_MS, self._close)

    def _show_error(self, message):
        """Show error message in popup."""
        self._clear_content()
        tk.Label(
            self._content, text=f'Error: {message}',
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['error'],
            font=Theme.FONTS['default'],
            wraplength=self.POPUP_MIN_WIDTH - 70
        ).pack(pady=20)
        self._update_popup_geometry()

    # ---- Animation ----

    def _start_animation(self):
        """Cycle the listening dot animation."""
        if self._cancel.is_set() or self._closed:
            return
        self._anim_frame = (self._anim_frame + 1) % len(self.ANIM_FRAMES)
        self._anim_var.set(self.ANIM_FRAMES[self._anim_frame])
        self._anim_id = self._popup.after(self.ANIM_MS, self._start_animation)

    # ---- Detection ----

    def _start_detection(self, device_type):
        """Start detection thread for keyboard or mouse."""
        thread = threading.Thread(
            target=self._detection_thread,
            args=(device_type,),
            daemon=True
        )
        thread.start()

    def _detection_thread(self, device_type):
        """Background thread: poll for device input with cancellation."""
        try:
            from interception.constants import FilterKeyFlag, FilterMouseButtonFlag
            from interception.interception import Interception

            context = Interception()
            try:
                if device_type == 'keyboard':
                    context.set_filter(context.is_keyboard, FilterKeyFlag.FILTER_KEY_ALL)
                    while not self._cancel.is_set():
                        device = context.await_input(self.POLL_MS)
                        if device is None:
                            continue
                        stroke = context.devices[device].receive()
                        if stroke and getattr(stroke, 'code', None):
                            self._popup.after(0, self._on_detected, 'keyboard', device)
                            return
                        if stroke:
                            context.send(device, stroke)
                else:
                    context.set_filter(context.is_mouse, FilterMouseButtonFlag.FILTER_MOUSE_ALL)
                    while not self._cancel.is_set():
                        device = context.await_input(self.POLL_MS)
                        if device is None:
                            continue
                        stroke = context.devices[device].receive()
                        if not context.is_keyboard(device):
                            self._popup.after(0, self._on_detected, 'mouse', device)
                            return
                        if stroke:
                            context.send(device, stroke)
            finally:
                context.destroy()
        except Exception as e:
            if not self._cancel.is_set():
                try:
                    self._popup.after(0, self._show_error, str(e))
                except Exception:
                    pass

    def _on_detected(self, device_type, device_id):
        """Handle device detection (called on main thread)."""
        if self._closed:
            return
        try:
            if device_type == 'keyboard':
                interception.inputs.set_devices(keyboard=device_id)
                print(f'[✓] Keyboard calibrated: device {device_id}')
            else:
                interception.inputs.set_devices(mouse=device_id)
                print(f'[✓] Mouse calibrated: device {device_id}')

            save_devices(interception.inputs.get_keyboard(), interception.inputs.get_mouse())

            # Advance to mouse if doing both, otherwise show success
            if device_type == 'keyboard' and self._device_type == 'both':
                self._show_detection_step('mouse')
            else:
                self._show_success()
        except Exception as e:
            self._show_error(str(e))

    # ---- Close / Skip ----

    def _skip(self):
        """Skip calibration and close popup."""
        self._cancel.set()
        print('[~] Device calibration skipped')
        self._close()

    def _close(self):
        """Close popup and invoke completion callback."""
        if self._closed:
            return
        self._closed = True
        self._cancel.set()
        if self._anim_id:
            try:
                self._popup.after_cancel(self._anim_id)
            except Exception:
                pass
        try:
            self._popup.grab_release()
        except Exception:
            pass
        try:
            self._popup.destroy()
        except Exception:
            pass
        if self._on_complete:
            self._on_complete()


# ---------------------------------------------------------------------------
# Settings Panel
# ---------------------------------------------------------------------------

class DeviceSettings(LabelFrame):
    """Panel for viewing and reconfiguring Interception device IDs."""

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Device Settings', **kwargs)

        try:
            self._keyboard_id = str(interception.inputs.get_keyboard())
            self._mouse_id = str(interception.inputs.get_mouse())
            self._driver_installed = _driver_installed()
        except Exception:
            self._keyboard_id = '1'
            self._mouse_id = '11'
            self._driver_installed = False

        self._create_ui()

    def _create_ui(self):
        """Create the settings panel UI."""
        container = tk.Frame(self, bg=Theme.COLORS['bg_secondary'])
        container.pack(fill='x', padx=10, pady=10)

        info_text = 'Devices calibrated at startup. Use Recalibrate to re-detect.'
        if not self._driver_installed:
            info_text = '\u26a0 Interception driver not installed. Using default values.'

        tk.Label(
            container, text=info_text,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small'],
            wraplength=300, justify='left'
        ).pack(fill='x', pady=(0, 10))

        # Device rows
        self.keyboard_var = tk.StringVar(value=self._keyboard_id)
        self._create_device_row(container, 'Keyboard ID:', self.keyboard_var, 'keyboard', pady=(0, 5))

        self.mouse_var = tk.StringVar(value=self._mouse_id)
        self._create_device_row(container, 'Mouse ID:', self.mouse_var, 'mouse', pady=(0, 10))

        # Status label
        self.status_var = tk.StringVar(value='')
        tk.Label(
            container, textvariable=self.status_var,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small']
        ).pack(fill='x', pady=(0, 10))

        # Freeze frame
        freeze_frame = tk.Frame(container, bg=Theme.COLORS['bg_secondary'])
        freeze_frame.pack(fill='x', pady=(0, 5))

        self._frozen_var = tk.BooleanVar(value=is_frozen())
        tk.Checkbutton(
            freeze_frame, text='Freeze Settings',
            variable=self._frozen_var,
            command=self._toggle_freeze,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['bg_secondary'],
            activeforeground=Theme.COLORS['text'],
            selectcolor=Theme.COLORS['bg_tertiary'],
            font=Theme.FONTS['default']
        ).pack(side='left')

        tk.Button(
            freeze_frame, text='Reset to Auto-Detect',
            command=self._reset_to_auto,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0, padx=8, pady=2,
            font=Theme.FONTS['small']
        ).pack(side='right')

        tk.Label(
            container,
            text='Freeze: Keep current IDs across restarts without re-calibrating.',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small'],
            wraplength=300, justify='left'
        ).pack(fill='x')

    def _create_device_row(self, parent, label_text, var, device_type, pady=(0, 5)):
        """Create a device ID display row with label, value, and recalibrate button."""
        frame = tk.Frame(parent, bg=Theme.COLORS['bg_secondary'])
        frame.pack(fill='x', pady=pady)

        tk.Label(
            frame, text=label_text,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            width=12, anchor='w'
        ).pack(side='left')

        tk.Label(
            frame, textvariable=var,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            width=6, relief='solid', borderwidth=1
        ).pack(side='left', padx=(0, 10))

        tk.Button(
            frame, text='Recalibrate',
            command=lambda: self._recalibrate(device_type),
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0, padx=8, pady=2,
            font=Theme.FONTS['small']
        ).pack(side='left')

    def refresh(self):
        """Refresh displayed device IDs from interception globals."""
        try:
            self.keyboard_var.set(str(interception.inputs.get_keyboard()))
            self.mouse_var.set(str(interception.inputs.get_mouse()))
            self.status_var.set('')
        except Exception:
            pass

    def _recalibrate(self, device_type):
        """Open calibration popup for a specific device type."""
        if not self._check_driver():
            return
        root = self.winfo_toplevel()
        DeviceCalibrationPopup(root, device_type=device_type, on_complete=self.refresh)

    def _check_driver(self) -> bool:
        """Check if Interception driver is available."""
        if interception is None:
            self.status_var.set('Error: Interception module not found.')
            return False
        if not _driver_installed():
            self.status_var.set('Error: Interception driver not installed.')
            return False
        return True

    def _toggle_freeze(self):
        """Toggle frozen state for device settings."""
        frozen = self._frozen_var.get()
        set_frozen(frozen)
        if frozen:
            self.status_var.set('Settings frozen \u2014 saved IDs will be used on restart')
            print('[✓] Device settings frozen')
        else:
            self.status_var.set('Settings unfrozen \u2014 will calibrate on next restart')
            print('[~] Device settings unfrozen')

    def _reset_to_auto(self):
        """Reset to auto-detect mode by removing saved config."""
        try:
            if os.path.exists(DEVICE_CONFIG_FILE):
                os.remove(DEVICE_CONFIG_FILE)
            self._frozen_var.set(False)
            self.status_var.set('Reset \u2014 will calibrate on next restart')
            print('[~] Device settings reset to auto-detect')
        except Exception as e:
            self.status_var.set(f'Reset failed: {e}')


# ---------------------------------------------------------------------------
# Startup Calibration
# ---------------------------------------------------------------------------

def _safe_print(msg: str):
    """Print with fallback for consoles that can't encode Unicode (e.g. cp1252)."""
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode('ascii', errors='replace').decode('ascii'))


def _mark_devices_ready(on_complete):
    """Wrap on_complete so the VM mouse self-test (vkeys) runs on the applied devices."""
    def done():
        from src.common.vkeys import DEVICES_READY
        DEVICES_READY.set()
        if on_complete:
            on_complete()
    return done


def show_startup_calibration(root, on_complete=None):
    """
    Configure Interception devices on startup without user interaction.

    Priority:
    1. Frozen settings — apply saved IDs with HWID verification/rescan
    2. Saved config (not frozen) — apply saved IDs, backfill HWIDs
    3. No saved config — HWID auto-detect scan (non-blocking)
    4. Interactive popup — last resort if no config and scan finds nothing

    Call after the GUI is fully loaded.
    """
    on_complete = _mark_devices_ready(on_complete)
    if is_frozen():
        _apply_frozen_devices()
        _safe_print('[~] Device settings frozen -- skipping startup calibration')
        if on_complete:
            on_complete()
        return

    if interception is None:
        print('[~] Interception module not found -- skipping startup calibration')
        if on_complete:
            on_complete()
        return
    if not _driver_installed():
        print('[~] Interception driver not installed -- skipping startup calibration')
        if on_complete:
            on_complete()
        return

    # Check for existing saved config (from previous calibration)
    saved = load_saved_devices()
    saved_kb = saved.get('keyboard_id')
    saved_ms = saved.get('mouse_id')

    if saved_kb is not None and saved_ms is not None:
        # Apply saved config and backfill HWIDs if missing
        kb_id = int(saved_kb)
        ms_id = int(saved_ms)
        interception.inputs.set_devices(keyboard=kb_id, mouse=ms_id)

        # Backfill HWIDs for future verification
        if not saved.get('keyboard_hwid') or not saved.get('mouse_hwid'):
            kb_hwid = _normalize_hwid(_get_hwid(kb_id))
            ms_hwid = _normalize_hwid(_get_hwid(ms_id))
            save_devices(kb_id, ms_id, keyboard_hwid=kb_hwid, mouse_hwid=ms_hwid)
            _safe_print(f'[+] Applied saved devices: keyboard={kb_id}, mouse={ms_id} (backfilled HWIDs)')
        else:
            # Verify HWIDs still match, rescan if shifted
            new_kb = _verify_or_rescan(
                kb_id, saved.get('keyboard_hwid', ''),
                start=0, end=10, label='keyboard')
            new_ms = _verify_or_rescan(
                ms_id, saved.get('mouse_hwid', ''),
                start=10, end=20, label='mouse')
            interception.inputs.set_devices(keyboard=new_kb, mouse=new_ms)
            if new_kb != kb_id or new_ms != ms_id:
                kb_hwid = _normalize_hwid(_get_hwid(new_kb))
                ms_hwid = _normalize_hwid(_get_hwid(new_ms))
                save_devices(new_kb, new_ms, keyboard_hwid=kb_hwid, mouse_hwid=ms_hwid)
                _safe_print(f'[+] Remapped devices: keyboard={new_kb}, mouse={new_ms}')
            else:
                _safe_print(f'[+] Applied saved devices: keyboard={kb_id}, mouse={ms_id} (HWIDs verified)')

        if on_complete:
            on_complete()
        return

    # No saved config — HWID auto-detect (non-blocking, no user interaction)
    print('[~] No saved device config -- running HWID auto-detect...')
    kb_id, ms_id = _auto_detect_devices_quick()

    kb_hwid = _normalize_hwid(_get_hwid(kb_id))
    ms_hwid = _normalize_hwid(_get_hwid(ms_id))

    if kb_id == 1 and ms_id == 11 and not kb_hwid and not ms_hwid:
        # HWID scan returned defaults with no actual hardware IDs —
        # fall back to interactive popup as last resort
        print('[!] HWID scan found no devices -- falling back to interactive calibration')
        DeviceCalibrationPopup(root, device_type='both', on_complete=on_complete)
        return

    # Apply auto-detected devices
    interception.inputs.set_devices(keyboard=kb_id, mouse=ms_id)
    save_devices(kb_id, ms_id, keyboard_hwid=kb_hwid, mouse_hwid=ms_hwid)
    _safe_print(f'[+] Auto-detected devices: keyboard={kb_id}, mouse={ms_id}')

    if on_complete:
        on_complete()
