"""
Device Settings Panel - Configure Interception Device IDs.

This module provides a GUI panel for configuring keyboard and mouse
device IDs used by the Interception driver. Devices are auto-detected
on startup. Users can recalibrate if the wrong device was selected.
"""

import os
import json
import tkinter as tk
from tkinter import messagebox
import threading
from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme


# Device configuration file
DEVICE_CONFIG_FILE = '.settings/device_config.json'


def load_device_config():
    """Load device configuration from file."""
    try:
        if os.path.exists(DEVICE_CONFIG_FILE):
            with open(DEVICE_CONFIG_FILE, 'r') as f:
                return json.load(f)
    except Exception:
        pass
    return {'keyboard_id': None, 'mouse_id': None}


def save_device_config(config):
    """Save device configuration to file."""
    os.makedirs(os.path.dirname(DEVICE_CONFIG_FILE), exist_ok=True)
    with open(DEVICE_CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=2)


class DeviceSettings(LabelFrame):
    """
    Panel for configuring Interception device IDs.
    
    Devices are auto-detected on startup. Users can:
    - View current device IDs
    - Manually change device IDs
    - Recalibrate by detecting devices (press key / click mouse)
    - Save settings to .env file
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Device Settings', **kwargs)
        
        # Get current values from interception module (auto-detected)
        try:
            import interception
            self._keyboard_id = str(interception.inputs.keyboard)
            self._mouse_id = str(interception.inputs.mouse)
        except Exception:
            self._keyboard_id = os.getenv('KDEVICE', '1')
            self._mouse_id = os.getenv('MDEVICE', '11')
        
        self._detecting = False
        self._create_ui()
    
    def _create_ui(self):
        """Create the settings panel UI."""
        # Main container
        container = tk.Frame(self, bg=Theme.COLORS['bg_secondary'])
        container.pack(fill='x', padx=10, pady=10)
        
        # Info label
        info_label = tk.Label(
            container,
            text='Devices are auto-detected on startup. Click "Recalibrate" if wrong device selected.',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small'],
            wraplength=300,
            justify='left'
        )
        info_label.pack(fill='x', pady=(0, 10))
        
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
        self.keyboard_entry = tk.Entry(
            kb_frame,
            textvariable=self.keyboard_var,
            width=8,
            bg=Theme.COLORS['bg_input'],
            fg=Theme.COLORS['text'],
            insertbackground=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            borderwidth=1,
            relief='solid'
        )
        self.keyboard_entry.pack(side='left', padx=(0, 10))
        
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
        self.mouse_entry = tk.Entry(
            mouse_frame,
            textvariable=self.mouse_var,
            width=8,
            bg=Theme.COLORS['bg_input'],
            fg=Theme.COLORS['text'],
            insertbackground=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            borderwidth=1,
            relief='solid'
        )
        self.mouse_entry.pack(side='left', padx=(0, 10))
        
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
        
        # Save button
        btn_frame = tk.Frame(container, bg=Theme.COLORS['bg_secondary'])
        btn_frame.pack(fill='x', pady=(5, 0))
        
        save_btn = tk.Button(
            btn_frame,
            text='Save & Apply',
            command=self._save_settings,
            bg=Theme.COLORS['accent'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent_hover'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=15,
            pady=5,
            font=Theme.FONTS['default']
        )
        save_btn.pack(side='right')
    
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
                self.keyboard_var.set(str(device_id))
                self.status_var.set(f'Keyboard detected: {device_id}')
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
        self.status_var.set('Click any mouse button to detect...')
        self.detect_mouse_btn.config(state='disabled', text='Waiting...')
        
        def detect():
            try:
                import interception
                device_id = interception.listen_to_mouse()
                self.mouse_var.set(str(device_id))
                self.status_var.set(f'Mouse detected: {device_id}')
            except Exception as e:
                self.status_var.set(f'Detection failed: {e}')
            finally:
                self._detecting = False
                self.detect_mouse_btn.config(state='normal', text='Recalibrate')
        
        thread = threading.Thread(target=detect, daemon=True)
        thread.start()
    
    def _save_settings(self):
        """Save device settings to .env file and apply them."""
        keyboard_id = self.keyboard_var.get().strip()
        mouse_id = self.mouse_var.get().strip()
        
        # Validate
        if keyboard_id and not keyboard_id.isdigit():
            messagebox.showerror('Invalid Input', 'Keyboard ID must be a number')
            return
        if mouse_id and not mouse_id.isdigit():
            messagebox.showerror('Invalid Input', 'Mouse ID must be a number')
            return
        
        # Update .env file
        self._update_env_file(keyboard_id, mouse_id)
        
        # Save device config
        config = {
            'keyboard_id': int(keyboard_id) if keyboard_id else None,
            'mouse_id': int(mouse_id) if mouse_id else None
        }
        save_device_config(config)
        
        # Apply to interception
        try:
            import interception
            if keyboard_id:
                interception.inputs.keyboard = int(keyboard_id)
                os.environ['KDEVICE'] = keyboard_id
            if mouse_id:
                interception.inputs.mouse = int(mouse_id)
                os.environ['MDEVICE'] = mouse_id
            
            self.status_var.set('Settings saved and applied!')
            print(f'[✓] Device settings saved: keyboard={keyboard_id}, mouse={mouse_id}')
        except Exception as e:
            self.status_var.set(f'Saved, but apply failed: {e}')
    
    def _update_env_file(self, keyboard_id, mouse_id):
        """Update .env file with device IDs."""
        env_path = '.env'
        env_lines = []
        
        if os.path.exists(env_path):
            with open(env_path, 'r') as f:
                env_lines = f.readlines()
        
        # Update or add KDEVICE and MDEVICE
        kdevice_found = False
        mdevice_found = False
        
        for i, line in enumerate(env_lines):
            if line.startswith('KDEVICE='):
                env_lines[i] = f'KDEVICE={keyboard_id}\n'
                kdevice_found = True
            elif line.startswith('MDEVICE='):
                env_lines[i] = f'MDEVICE={mouse_id}\n'
                mdevice_found = True
        
        if not kdevice_found and keyboard_id:
            env_lines.append(f'KDEVICE={keyboard_id}\n')
        if not mdevice_found and mouse_id:
            env_lines.append(f'MDEVICE={mouse_id}\n')
        
        with open(env_path, 'w') as f:
            f.writelines(env_lines)
