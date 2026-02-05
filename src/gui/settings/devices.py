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


DEVICE_CONFIG_FILE = '.settings/devices.json'


def load_saved_devices():
    """Load previously saved device IDs."""
    try:
        if os.path.exists(DEVICE_CONFIG_FILE):
            with open(DEVICE_CONFIG_FILE, 'r') as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def save_devices(keyboard_id: int, mouse_id: int):
    """Save device IDs for next startup."""
    os.makedirs(os.path.dirname(DEVICE_CONFIG_FILE), exist_ok=True)
    with open(DEVICE_CONFIG_FILE, 'w') as f:
        json.dump({'keyboard_id': keyboard_id, 'mouse_id': mouse_id}, f)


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
        self.status_label.pack(fill='x')
    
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
