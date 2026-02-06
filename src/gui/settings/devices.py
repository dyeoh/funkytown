"""
Device Settings Panel - Configure Interception Device IDs.

Simple panel showing current device IDs with recalibration option.
Devices are auto-detected via HWID scan at startup, but saved
recalibrated values are preferred if available.
"""

import os
import json
import tkinter as tk
from tkinter import messagebox
import threading
from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme


# Compute absolute path relative to project root (3 levels up from this file)
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DEVICE_CONFIG_FILE = os.path.join(_PROJECT_ROOT, '.settings', 'devices.json')


def load_saved_devices():
    """Load previously saved device IDs."""
    try:
        if os.path.exists(DEVICE_CONFIG_FILE):
            with open(DEVICE_CONFIG_FILE, 'r') as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def save_devices(keyboard_id: int, mouse_id: int, frozen: bool = None):
    """Save device IDs for next startup."""
    os.makedirs(os.path.dirname(DEVICE_CONFIG_FILE), exist_ok=True)
    # Preserve existing frozen state if not specified
    existing = load_saved_devices()
    if frozen is None:
        frozen = existing.get('frozen', False)
    with open(DEVICE_CONFIG_FILE, 'w') as f:
        json.dump({'keyboard_id': keyboard_id, 'mouse_id': mouse_id, 'frozen': frozen}, f)


def is_frozen() -> bool:
    """Check if device settings are frozen."""
    return load_saved_devices().get('frozen', False)


def set_frozen(frozen: bool):
    """Set frozen state without changing device IDs."""
    existing = load_saved_devices()
    # When freezing, prefer current interception device IDs over stale/default values
    try:
        import interception
        keyboard_id = interception.inputs.keyboard
        mouse_id = interception.inputs.mouse
    except Exception:
        # Fallback to existing saved or defaults if interception unavailable
        keyboard_id = existing.get('keyboard_id', 1)
        mouse_id = existing.get('mouse_id', 11)
    save_devices(keyboard_id, mouse_id, frozen=frozen)


class DeviceSettings(LabelFrame):
    """
    Panel for viewing and reconfiguring Interception device IDs.
    
    Devices are auto-detected at startup. Use Recalibrate to detect
    a specific device by pressing a key or moving the mouse.
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Device Settings', **kwargs)
        
        # Get current values from interception module
        try:
            import interception
            self._keyboard_id = str(interception.inputs.keyboard)
            self._mouse_id = str(interception.inputs.mouse)
            self._driver_installed = interception.INTERCEPTION_INSTALLED
        except Exception:
            self._keyboard_id = '1'
            self._mouse_id = '11'
            self._driver_installed = False
        
        self._detecting = False
        self._create_ui()
    
    def _create_ui(self):
        """Create the settings panel UI."""
        # Main container
        container = tk.Frame(self, bg=Theme.COLORS['bg_secondary'])
        container.pack(fill='x', padx=10, pady=10)
        
        # Info label
        info_text = 'Devices auto-detected at startup. Use Recalibrate to detect a specific device.'
        if not self._driver_installed:
            info_text = '⚠ Interception driver not installed. Using default values.'
        
        tk.Label(
            container,
            text=info_text,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small'],
            wraplength=300,
            justify='left'
        ).pack(fill='x', pady=(0, 10))
        
        # Keyboard device row
        kb_frame = tk.Frame(container, bg=Theme.COLORS['bg_secondary'])
        kb_frame.pack(fill='x', pady=(0, 5))
        
        tk.Label(
            kb_frame,
            text='Keyboard ID:',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            width=12,
            anchor='w'
        ).pack(side='left')
        
        self.keyboard_var = tk.StringVar(value=self._keyboard_id)
        self.keyboard_label = tk.Label(
            kb_frame,
            textvariable=self.keyboard_var,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            width=6,
            relief='solid',
            borderwidth=1
        )
        self.keyboard_label.pack(side='left', padx=(0, 10))
        
        self.detect_kb_btn = tk.Button(
            kb_frame,
            text='Recalibrate',
            command=self._detect_keyboard,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=8,
            pady=2,
            font=Theme.FONTS['small']
        )
        self.detect_kb_btn.pack(side='left')
        
        # Mouse device row
        mouse_frame = tk.Frame(container, bg=Theme.COLORS['bg_secondary'])
        mouse_frame.pack(fill='x', pady=(0, 10))
        
        tk.Label(
            mouse_frame,
            text='Mouse ID:',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            width=12,
            anchor='w'
        ).pack(side='left')
        
        self.mouse_var = tk.StringVar(value=self._mouse_id)
        self.mouse_label = tk.Label(
            mouse_frame,
            textvariable=self.mouse_var,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            width=6,
            relief='solid',
            borderwidth=1
        )
        self.mouse_label.pack(side='left', padx=(0, 10))
        
        self.detect_mouse_btn = tk.Button(
            mouse_frame,
            text='Recalibrate',
            command=self._detect_mouse,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=8,
            pady=2,
            font=Theme.FONTS['small']
        )
        self.detect_mouse_btn.pack(side='left')
        
        # Status label
        self.status_var = tk.StringVar(value='')
        self.status_label = tk.Label(
            container,
            textvariable=self.status_var,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small']
        )
        self.status_label.pack(fill='x', pady=(0, 10))
        
        # Freeze checkbox frame
        freeze_frame = tk.Frame(container, bg=Theme.COLORS['bg_secondary'])
        freeze_frame.pack(fill='x', pady=(0, 5))
        
        self._frozen_var = tk.BooleanVar(value=is_frozen())
        freeze_cb = tk.Checkbutton(
            freeze_frame,
            text='Freeze Settings',
            variable=self._frozen_var,
            command=self._toggle_freeze,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['bg_secondary'],
            activeforeground=Theme.COLORS['text'],
            selectcolor=Theme.COLORS['bg_tertiary'],
            font=Theme.FONTS['default']
        )
        freeze_cb.pack(side='left')
        
        # Reset to auto-detect button
        self.reset_btn = tk.Button(
            freeze_frame,
            text='Reset to Auto-Detect',
            command=self._reset_to_auto,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=8,
            pady=2,
            font=Theme.FONTS['small']
        )
        self.reset_btn.pack(side='right')
        
        # Freeze description
        freeze_desc = tk.Label(
            container,
            text='Freeze: Skip auto-detect, always use saved IDs. Uncheck to re-enable auto-detect.',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small'],
            wraplength=300,
            justify='left'
        )
        freeze_desc.pack(fill='x')
    
    def _check_driver_available(self) -> bool:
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
    
    def _detect_keyboard(self):
        """Start keyboard device detection via key press."""
        if self._detecting:
            return
        
        if not self._check_driver_available():
            return
        
        self._detecting = True
        self.status_var.set('Press any key to detect keyboard...')
        self.detect_kb_btn.config(state='disabled', text='Waiting...')
        
        def detect():
            try:
                import interception
                device_id = interception.listen_to_keyboard()
                interception.inputs.keyboard = device_id
                self.keyboard_var.set(str(device_id))
                self.status_var.set(f'Keyboard set to device {device_id}')
                print(f'[✓] Keyboard recalibrated: {device_id}')
                # Save for next startup
                save_devices(device_id, interception.inputs.mouse)
            except Exception as e:
                self.status_var.set(f'Detection failed: {e}')
            finally:
                self._detecting = False
                self.detect_kb_btn.config(state='normal', text='Recalibrate')
        
        thread = threading.Thread(target=detect, daemon=True)
        thread.start()
    
    def _detect_mouse(self):
        """Start mouse device detection via click."""
        if self._detecting:
            return
        
        if not self._check_driver_available():
            return
        
        self._detecting = True
        self.status_var.set('Move your mouse to detect...')
        self.detect_mouse_btn.config(state='disabled', text='Waiting...')
        
        def detect():
            try:
                import interception
                device_id = interception.listen_to_mouse()
                interception.inputs.mouse = device_id
                self.mouse_var.set(str(device_id))
                self.status_var.set(f'Mouse set to device {device_id}')
                print(f'[✓] Mouse recalibrated: {device_id}')
                # Save for next startup
                save_devices(interception.inputs.keyboard, device_id)
            except Exception as e:
                self.status_var.set(f'Detection failed: {e}')
            finally:
                self._detecting = False
                self.detect_mouse_btn.config(state='normal', text='Recalibrate')
        
        thread = threading.Thread(target=detect, daemon=True)
        thread.start()
    
    def _toggle_freeze(self):
        """Toggle frozen state for device settings."""
        frozen = self._frozen_var.get()
        set_frozen(frozen)
        if frozen:
            self.status_var.set('Settings frozen - will use saved IDs on restart')
            print('[✓] Device settings frozen')
        else:
            self.status_var.set('Settings unfrozen - will auto-detect on restart')
            print('[~] Device settings unfrozen (auto-detect enabled)')
    
    def _reset_to_auto(self):
        """Reset to auto-detect mode by removing saved config."""
        try:
            if os.path.exists(DEVICE_CONFIG_FILE):
                os.remove(DEVICE_CONFIG_FILE)
            self._frozen_var.set(False)
            self.status_var.set('Reset complete - will auto-detect on next restart')
            print('[~] Device settings reset to auto-detect')
        except Exception as e:
            self.status_var.set(f'Reset failed: {e}')
