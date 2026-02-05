"""
Device Settings Panel - Configure Interception Device IDs.

This module provides a GUI panel for configuring keyboard and mouse
device IDs used by the Interception driver. 

Detection Modes:
- Auto: Silently monitors input in background to detect active devices
- Manual: User specifies device IDs directly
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

# Detection modes
MODE_AUTO = 'auto'
MODE_MANUAL = 'manual'


def load_device_config():
    """Load device configuration from file."""
    try:
        if os.path.exists(DEVICE_CONFIG_FILE):
            with open(DEVICE_CONFIG_FILE, 'r') as f:
                return json.load(f)
    except Exception:
        pass
    return {'mode': MODE_AUTO, 'keyboard_id': None, 'mouse_id': None}


def save_device_config(config):
    """Save device configuration to file."""
    os.makedirs(os.path.dirname(DEVICE_CONFIG_FILE), exist_ok=True)
    with open(DEVICE_CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=2)


def start_background_detection():
    """
    Start silent background detection of keyboard and mouse devices.
    
    Monitors actual input events and logs which devices are being used.
    Updates the config file when devices are detected.
    """
    def detect_loop():
        try:
            import interception
            if not interception.INTERCEPTION_INSTALLED:
                return
            
            config = load_device_config()
            if config.get('mode') != MODE_AUTO:
                return
            
            keyboard_detected = config.get('keyboard_id') is not None
            mouse_detected = config.get('mouse_id') is not None
            
            # If both already detected, no need to monitor
            if keyboard_detected and mouse_detected:
                return
            
            print("[~] Starting background device detection...")
            
            # Monitor for input events
            while True:
                device = interception.interception.wait(1000)  # 1 second timeout
                if device == 0:
                    continue  # Timeout, check again
                
                config = load_device_config()
                if config.get('mode') != MODE_AUTO:
                    break  # Mode changed, stop monitoring
                
                # Check if it's a keyboard or mouse
                if interception.interception.is_keyboard(device) and not keyboard_detected:
                    config['keyboard_id'] = device
                    save_device_config(config)
                    interception.inputs.keyboard = device
                    print(f"[~] Background detected keyboard: {device}")
                    keyboard_detected = True
                elif interception.interception.is_mouse(device) and not mouse_detected:
                    config['mouse_id'] = device
                    save_device_config(config)
                    interception.inputs.mouse = device
                    print(f"[~] Background detected mouse: {device}")
                    mouse_detected = True
                
                # Stop if both detected
                if keyboard_detected and mouse_detected:
                    print("[✓] Background detection complete")
                    break
                    
        except Exception as e:
            print(f"[!] Background detection error: {e}")
    
    thread = threading.Thread(target=detect_loop, daemon=True)
    thread.start()


class DeviceSettings(LabelFrame):
    """
    Panel for configuring Interception device IDs.
    
    Supports two detection modes:
    - Auto: Silently monitors input in background to detect active devices
    - Manual: User specifies device IDs directly
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Device Settings', **kwargs)
        
        # Load config
        config = load_device_config()
        self._mode = config.get('mode', MODE_AUTO)
        
        # Get current values from interception module
        try:
            import interception
            self._keyboard_id = str(config.get('keyboard_id') or interception.inputs.keyboard)
            self._mouse_id = str(config.get('mouse_id') or interception.inputs.mouse)
        except Exception:
            self._keyboard_id = str(config.get('keyboard_id') or '1')
            self._mouse_id = str(config.get('mouse_id') or '11')
        
        self._detecting = False
        self._create_ui()
    
    def _create_ui(self):
        """Create the settings panel UI."""
        # Main container
        container = tk.Frame(self, bg=Theme.COLORS['bg_secondary'])
        container.pack(fill='x', padx=10, pady=10)
        
        # Mode selection
        mode_frame = tk.Frame(container, bg=Theme.COLORS['bg_secondary'])
        mode_frame.pack(fill='x', pady=(0, 10))
        
        tk.Label(
            mode_frame,
            text='Detection Mode:',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default']
        ).pack(side='left')
        
        self.mode_var = tk.StringVar(value=self._mode)
        
        auto_rb = tk.Radiobutton(
            mode_frame,
            text='Auto',
            variable=self.mode_var,
            value=MODE_AUTO,
            command=self._on_mode_change,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            selectcolor=Theme.COLORS['bg_tertiary'],
            activebackground=Theme.COLORS['bg_secondary'],
            activeforeground=Theme.COLORS['text'],
            font=Theme.FONTS['small']
        )
        auto_rb.pack(side='left', padx=(10, 5))
        
        manual_rb = tk.Radiobutton(
            mode_frame,
            text='Manual',
            variable=self.mode_var,
            value=MODE_MANUAL,
            command=self._on_mode_change,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            selectcolor=Theme.COLORS['bg_tertiary'],
            activebackground=Theme.COLORS['bg_secondary'],
            activeforeground=Theme.COLORS['text'],
            font=Theme.FONTS['small']
        )
        manual_rb.pack(side='left')
        
        # Info label (changes based on mode)
        self.info_var = tk.StringVar()
        self._update_info_text()
        
        self.info_label = tk.Label(
            container,
            textvariable=self.info_var,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small'],
            wraplength=300,
            justify='left'
        )
        self.info_label.pack(fill='x', pady=(0, 10))
        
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
        
        # Button frame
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
        
        # Save as Manual button (only shown in Auto mode)
        self.save_manual_btn = tk.Button(
            btn_frame,
            text='Save as Manual',
            command=self._save_as_manual,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=10,
            pady=5,
            font=Theme.FONTS['small']
        )
        self.save_manual_btn.pack(side='right', padx=(0, 10))
        
        # Update UI state based on mode
        self._update_ui_state()
    
    def _update_info_text(self):
        """Update info text based on current mode."""
        if self.mode_var.get() == MODE_AUTO:
            self.info_var.set('Auto mode: Devices detected silently in background by monitoring input.')
        else:
            self.info_var.set('Manual mode: Enter device IDs manually. Use Recalibrate to detect.')
    
    def _on_mode_change(self):
        """Handle mode change."""
        self._update_info_text()
        self._update_ui_state()
        
        # If switching to auto mode, start background detection
        if self.mode_var.get() == MODE_AUTO:
            start_background_detection()
    
    def _update_ui_state(self):
        """Update UI element states based on mode."""
        mode = self.mode_var.get()
        if mode == MODE_AUTO:
            # In auto mode, entries are read-only (display only)
            self.keyboard_entry.config(state='disabled')
            self.mouse_entry.config(state='disabled')
            # Show "Save as Manual" button
            self.save_manual_btn.pack(side='right', padx=(0, 10))
        else:
            # In manual mode, entries are editable
            self.keyboard_entry.config(state='normal')
            self.mouse_entry.config(state='normal')
            # Hide "Save as Manual" button
            self.save_manual_btn.pack_forget()
    
    def _save_as_manual(self):
        """Save current auto-detected values as manual mode settings."""
        # Get current values
        keyboard_id = self.keyboard_var.get()
        mouse_id = self.mouse_var.get()
        
        try:
            kb_id = int(keyboard_id)
            m_id = int(mouse_id)
        except ValueError:
            messagebox.showerror('Error', 'Cannot save: Invalid device ID values')
            return
        
        # Save config with manual mode
        config = {
            'mode': MODE_MANUAL,
            'keyboard_id': kb_id,
            'mouse_id': m_id
        }
        save_device_config(config)
        
        # Switch UI to manual mode
        self.mode_var.set(MODE_MANUAL)
        self._update_info_text()
        self._update_ui_state()
        
        self.status_var.set(f'Saved as manual: KB={kb_id}, Mouse={m_id}')
        messagebox.showinfo('Success', 'Current settings saved as manual mode values')
    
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
        """Save device settings to config file and apply them."""
        mode = self.mode_var.get()
        keyboard_id = self.keyboard_var.get().strip()
        mouse_id = self.mouse_var.get().strip()
        
        # Validate
        if keyboard_id and not keyboard_id.isdigit():
            messagebox.showerror('Invalid Input', 'Keyboard ID must be a number')
            return
        if mouse_id and not mouse_id.isdigit():
            messagebox.showerror('Invalid Input', 'Mouse ID must be a number')
            return
        
        # Save device config with mode
        config = {
            'mode': mode,
            'keyboard_id': int(keyboard_id) if keyboard_id else None,
            'mouse_id': int(mouse_id) if mouse_id else None
        }
        save_device_config(config)
        
        # Apply to interception
        try:
            import interception
            if keyboard_id:
                interception.inputs.keyboard = int(keyboard_id)
            if mouse_id:
                interception.inputs.mouse = int(mouse_id)
            
            self.status_var.set(f'Settings saved ({mode} mode)!')
            print(f'[✓] Device settings saved: mode={mode}, keyboard={keyboard_id}, mouse={mouse_id}')
            
            # Start background detection if in auto mode
            if mode == MODE_AUTO:
                start_background_detection()
        except Exception as e:
            self.status_var.set(f'Saved, but apply failed: {e}')
