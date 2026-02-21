"""
Device Settings Panel and Calibration Popup.

Provides:
- DeviceCalibrationPopup: Modal popup for interactive keyboard/mouse detection
- DeviceSettings: Settings panel with device IDs, recalibrate, freeze toggle
- show_startup_calibration(): Triggers calibration popup on startup if not frozen
"""

import os
import json
import tkinter as tk
import threading
from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme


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
            with open(DEVICE_CONFIG_FILE, 'r') as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def save_devices(keyboard_id: int, mouse_id: int, frozen: bool = None):
    """Save device IDs, HWIDs, and freeze state to config file."""
    os.makedirs(os.path.dirname(DEVICE_CONFIG_FILE), exist_ok=True)
    existing = load_saved_devices()
    if frozen is None:
        frozen = existing.get('frozen', False)

    keyboard_hwid = ''
    mouse_hwid = ''
    try:
        from interception.inputs import interception as _icp
        if _icp is not None:
            raw_kb = _icp.get_HWID(keyboard_id) or ''
            raw_ms = _icp.get_HWID(mouse_id) or ''
            # Strip trailing null bytes — Interception returns null-terminated
            # strings that survive JSON round-trips inconsistently
            keyboard_hwid = raw_kb.rstrip('\x00').strip()
            mouse_hwid = raw_ms.rstrip('\x00').strip()
    except Exception:
        pass

    with open(DEVICE_CONFIG_FILE, 'w') as f:
        json.dump({
            'keyboard_id': keyboard_id, 'keyboard_hwid': keyboard_hwid,
            'mouse_id': mouse_id, 'mouse_hwid': mouse_hwid,
            'frozen': frozen,
        }, f)


def is_frozen() -> bool:
    """Check if device settings are frozen (skip calibration on startup)."""
    return load_saved_devices().get('frozen', False)


def set_frozen(frozen: bool):
    """Set frozen state, saving current device IDs."""
    try:
        import interception
        keyboard_id = interception.inputs.keyboard
        mouse_id = interception.inputs.mouse
    except Exception:
        existing = load_saved_devices()
        keyboard_id = existing.get('keyboard_id', 1)
        mouse_id = existing.get('mouse_id', 11)
    save_devices(keyboard_id, mouse_id, frozen=frozen)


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
        'keyboard': ('\u2328', 'Keyboard Detection', 'Press any key on your keyboard\nto detect the correct device.'),
        'mouse':    ('\U0001f5b1', 'Mouse Detection', 'Move your mouse\nto detect the correct device.'),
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
            font=('Segoe UI', 10)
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
            font=('Segoe UI', 36)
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
            font=('Segoe UI', 14)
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
            font=('Segoe UI', 36)
        ).pack(pady=(10, 5))

        tk.Label(
            self._content, text='Devices Configured',
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['heading']
        ).pack(pady=(0, 15))

        # Device ID summary
        try:
            import interception
            kb_id = interception.inputs.keyboard
            mouse_id = interception.inputs.mouse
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
            from interception.interception import Interception
            from interception._consts import FilterKeyState, FilterMouseState

            context = Interception()
            try:
                if device_type == 'keyboard':
                    context.set_filter(context.is_keyboard, FilterKeyState.FILTER_KEY_ALL)
                    while not self._cancel.is_set():
                        device = context.wait(self.POLL_MS)
                        if device == 0:
                            continue
                        stroke = context.receive(device)
                        if stroke and stroke.code:
                            self._popup.after(0, self._on_detected, 'keyboard', device)
                            return
                        if stroke:
                            context.send(device, stroke)
                else:
                    context.set_filter(context.is_mouse, FilterMouseState.FILTER_MOUSE_ALL)
                    while not self._cancel.is_set():
                        device = context.wait(self.POLL_MS)
                        if device == 0:
                            continue
                        stroke = context.receive(device)
                        if not context.is_keyboard(device):
                            self._popup.after(0, self._on_detected, 'mouse', device)
                            return
                        if stroke:
                            context.send(device, stroke)
            finally:
                context._destroy_context()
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
            import interception
            if device_type == 'keyboard':
                interception.inputs.keyboard = device_id
                print(f'[✓] Keyboard calibrated: device {device_id}')
            else:
                interception.inputs.mouse = device_id
                print(f'[✓] Mouse calibrated: device {device_id}')

            save_devices(interception.inputs.keyboard, interception.inputs.mouse)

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
            import interception
            self._keyboard_id = str(interception.inputs.keyboard)
            self._mouse_id = str(interception.inputs.mouse)
            self._driver_installed = interception.INTERCEPTION_INSTALLED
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
            import interception
            self.keyboard_var.set(str(interception.inputs.keyboard))
            self.mouse_var.set(str(interception.inputs.mouse))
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
        try:
            import interception
            if not interception.INTERCEPTION_INSTALLED:
                self.status_var.set('Error: Interception driver not installed.')
                return False
            return True
        except ImportError:
            self.status_var.set('Error: Interception module not found.')
            return False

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

def _strip_null(s):
    """Strip trailing null bytes and whitespace from HWID strings."""
    if not s:
        return ''
    return s.rstrip('\x00').strip()


def _apply_frozen_devices():
    """Load frozen device IDs from config and apply to interception globals.

    Self-contained: uses only basic interception globals (keyboard, mouse)
    and get_HWID(). Does NOT import custom helper functions that only exist
    in the project's source tree but not in the installed egg.
    """
    cfg = load_saved_devices()
    kb_id = cfg.get('keyboard_id')
    ms_id = cfg.get('mouse_id')
    if kb_id is None or ms_id is None:
        return

    try:
        from interception import inputs as _inputs

        old_kb, old_ms = _inputs.keyboard, _inputs.mouse
        _inputs.keyboard = int(kb_id)
        _inputs.mouse = int(ms_id)

        # HWID verification — rescan if device IDs shifted after restart
        icp = getattr(_inputs, 'interception', None)
        if icp is not None:
            kb_hwid = _strip_null(cfg.get('keyboard_hwid', ''))
            ms_hwid = _strip_null(cfg.get('mouse_hwid', ''))

            if kb_hwid:
                actual = _strip_null(icp.get_HWID(_inputs.keyboard))
                if actual != kb_hwid:
                    print(f'[!] Keyboard HWID mismatch at device {_inputs.keyboard}'
                          f' (expected {kb_hwid!r}, got {actual!r}) — scanning...')
                    for d in range(0, 10):
                        if _strip_null(icp.get_HWID(d)) == kb_hwid:
                            _inputs.keyboard = d
                            print(f'[✓] Keyboard re-mapped: device {kb_id} → {d}')
                            break

            if ms_hwid:
                actual = _strip_null(icp.get_HWID(_inputs.mouse))
                if actual != ms_hwid:
                    print(f'[!] Mouse HWID mismatch at device {_inputs.mouse}'
                          f' (expected {ms_hwid!r}, got {actual!r}) — scanning...')
                    for d in range(10, 20):
                        if _strip_null(icp.get_HWID(d)) == ms_hwid:
                            _inputs.mouse = d
                            print(f'[✓] Mouse re-mapped: device {ms_id} → {d}')
                            break

        changed = (_inputs.keyboard != old_kb or _inputs.mouse != old_ms)
        if changed:
            print(f'[✓] Applied frozen devices: keyboard={_inputs.keyboard}, mouse={_inputs.mouse}'
                  f' (was {old_kb}, {old_ms})')
        else:
            print(f'[✓] Frozen devices confirmed: keyboard={_inputs.keyboard}, mouse={_inputs.mouse}')
    except Exception as e:
        print(f'[!] Failed to apply frozen devices: {e}')


def show_startup_calibration(root, on_complete=None):
    """
    Show calibration popup on startup if settings are not frozen.

    Call after the GUI is fully loaded. If frozen or driver not installed,
    skips and calls on_complete immediately.
    """
    # Check if calibration should run
    skip_reason = None
    _needs_recal = False
    try:
        from interception import inputs as _inputs
        _needs_recal = getattr(_inputs, 'needs_recalibration', False)
    except Exception:
        pass

    if is_frozen() and not _needs_recal:
        skip_reason = 'Device settings frozen'
        # Apply saved device IDs — inputs.py may not find the config if
        # pyinterception is installed outside the project tree
        _apply_frozen_devices()
    elif not is_frozen():
        try:
            import interception
            if not interception.INTERCEPTION_INSTALLED:
                skip_reason = 'Interception driver not installed'
        except ImportError:
            skip_reason = 'Interception module not found'

    if skip_reason:
        print(f'[~] {skip_reason} \u2014 skipping startup calibration')
        if on_complete:
            on_complete()
        return

    print('[~] Starting device calibration...')
    DeviceCalibrationPopup(root, device_type='both', on_complete=on_complete)
