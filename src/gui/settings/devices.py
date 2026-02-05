"""
Device Settings Panel - Configure Interception Device IDs.

This module provides a GUI panel for configuring keyboard and mouse
device IDs used by the Interception driver. Users can manually enter
IDs or use the detect feature to find their devices.

Device Configuration Modes:
- AUTO_DETECT: Shows popup on startup if not configured, prompts user to detect
- MANUAL: User enters device IDs manually (no startup popup)
- CONFIGURED: Devices already configured (no popup needed)
"""

import os
import json
import tkinter as tk
from tkinter import messagebox, Toplevel
import threading
from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme


# Device configuration mode constants
DEVICE_MODE_AUTO = 'auto_detect'
DEVICE_MODE_MANUAL = 'manual'
DEVICE_CONFIG_FILE = '.settings/device_config.json'


def load_device_config():
    """Load device configuration from file."""
    try:
        if os.path.exists(DEVICE_CONFIG_FILE):
            with open(DEVICE_CONFIG_FILE, 'r') as f:
                return json.load(f)
    except Exception:
        pass
    return {'mode': DEVICE_MODE_AUTO, 'keyboard_id': None, 'mouse_id': None}


def save_device_config(config):
    """Save device configuration to file."""
    os.makedirs(os.path.dirname(DEVICE_CONFIG_FILE), exist_ok=True)
    with open(DEVICE_CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=2)


class DeviceSetupDialog(Toplevel):
    """
    Modal dialog for first-time device configuration.
    
    Shows on startup when devices aren't configured, guiding the user
    through the auto-detection process with clear instructions.
    """
    
    def __init__(self, parent):
        super().__init__(parent)
        
        self.title('Device Configuration Required')
        self.configure(bg=Theme.COLORS['bg'])
        
        # Make modal
        self.transient(parent)
        self.grab_set()
        
        # Center on screen
        self.update_idletasks()
        width = 480
        height = 420
        x = (self.winfo_screenwidth() - width) // 2
        y = (self.winfo_screenheight() - height) // 2
        self.geometry(f'{width}x{height}+{x}+{y}')
        self.resizable(False, False)
        
        # Detection state
        self._keyboard_detected = False
        self._mouse_detected = False
        self._detecting = False
        self._keyboard_id = None
        self._mouse_id = None
        
        self._create_ui()
        
        # Focus this window
        self.focus_force()
    
    def _create_ui(self):
        """Create the dialog UI."""
        # Title
        title_frame = tk.Frame(self, bg=Theme.COLORS['accent'])
        title_frame.pack(fill='x')
        
        tk.Label(
            title_frame,
            text='⚙️ Device Setup',
            bg=Theme.COLORS['accent'],
            fg=Theme.COLORS['text'],
            font=('Segoe UI', 14, 'bold'),
            pady=12
        ).pack()
        
        # Main content
        content = tk.Frame(self, bg=Theme.COLORS['bg'], padx=20, pady=15)
        content.pack(fill='both', expand=True)
        
        # Explanation
        explanation = """Auto Maple needs to detect your keyboard and mouse devices 
to send inputs through the Interception driver.

This is a one-time setup. Your device IDs will be saved 
for future sessions."""
        
        tk.Label(
            content,
            text=explanation,
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            justify='left',
            wraplength=440
        ).pack(anchor='w', pady=(0, 15))
        
        # Keyboard section
        kb_frame = tk.Frame(content, bg=Theme.COLORS['bg_secondary'], padx=15, pady=12)
        kb_frame.pack(fill='x', pady=(0, 10))
        
        kb_header = tk.Frame(kb_frame, bg=Theme.COLORS['bg_secondary'])
        kb_header.pack(fill='x')
        
        self.kb_status_label = tk.Label(
            kb_header,
            text='⌨️ Keyboard:',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=('Segoe UI', 11, 'bold')
        )
        self.kb_status_label.pack(side='left')
        
        self.kb_id_label = tk.Label(
            kb_header,
            text='Not detected',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['default']
        )
        self.kb_id_label.pack(side='right')
        
        tk.Label(
            kb_frame,
            text='Click the button below, then press any key on your keyboard.',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small'],
            wraplength=400
        ).pack(anchor='w', pady=(5, 8))
        
        self.detect_kb_btn = tk.Button(
            kb_frame,
            text='🔍 Detect Keyboard',
            command=self._detect_keyboard,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=15,
            pady=6,
            font=Theme.FONTS['default'],
            cursor='hand2'
        )
        self.detect_kb_btn.pack(anchor='w')
        
        # Mouse section
        mouse_frame = tk.Frame(content, bg=Theme.COLORS['bg_secondary'], padx=15, pady=12)
        mouse_frame.pack(fill='x', pady=(0, 10))
        
        mouse_header = tk.Frame(mouse_frame, bg=Theme.COLORS['bg_secondary'])
        mouse_header.pack(fill='x')
        
        self.mouse_status_label = tk.Label(
            mouse_header,
            text='🖱️ Mouse:',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=('Segoe UI', 11, 'bold')
        )
        self.mouse_status_label.pack(side='left')
        
        self.mouse_id_label = tk.Label(
            mouse_header,
            text='Not detected',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['default']
        )
        self.mouse_id_label.pack(side='right')
        
        tk.Label(
            mouse_frame,
            text='Click the button below, then click any mouse button (left/right).',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small'],
            wraplength=400
        ).pack(anchor='w', pady=(5, 8))
        
        self.detect_mouse_btn = tk.Button(
            mouse_frame,
            text='🔍 Detect Mouse',
            command=self._detect_mouse,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=15,
            pady=6,
            font=Theme.FONTS['default'],
            cursor='hand2'
        )
        self.detect_mouse_btn.pack(anchor='w')
        
        # Status message
        self.status_var = tk.StringVar(value='')
        self.status_label = tk.Label(
            content,
            textvariable=self.status_var,
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['warning'],
            font=Theme.FONTS['small']
        )
        self.status_label.pack(fill='x', pady=(5, 0))
        
        # Buttons
        btn_frame = tk.Frame(content, bg=Theme.COLORS['bg'])
        btn_frame.pack(fill='x', pady=(15, 0))
        
        # Skip button (use defaults)
        skip_btn = tk.Button(
            btn_frame,
            text='Use Defaults',
            command=self._use_defaults,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text_secondary'],
            activebackground=Theme.COLORS['bg_secondary'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=15,
            pady=8,
            font=Theme.FONTS['default'],
            cursor='hand2'
        )
        skip_btn.pack(side='left')
        
        # Manual entry button
        manual_btn = tk.Button(
            btn_frame,
            text='Enter Manually',
            command=self._show_manual_entry,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text_secondary'],
            activebackground=Theme.COLORS['bg_secondary'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=15,
            pady=8,
            font=Theme.FONTS['default'],
            cursor='hand2'
        )
        manual_btn.pack(side='left', padx=10)
        
        # Save button
        self.save_btn = tk.Button(
            btn_frame,
            text='Save & Continue',
            command=self._save_and_close,
            bg=Theme.COLORS['accent'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent_hover'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=20,
            pady=8,
            font=('Segoe UI', 10, 'bold'),
            cursor='hand2',
            state='disabled'
        )
        self.save_btn.pack(side='right')
    
    def _detect_keyboard(self):
        """Start keyboard detection."""
        if self._detecting:
            return
        
        self._detecting = True
        self.detect_kb_btn.config(text='Waiting for key press...', state='disabled')
        self.status_var.set('Press any key on your keyboard...')
        
        def detect():
            try:
                import interception
                device_id = interception.listen_to_keyboard()
                self._keyboard_id = device_id
                self._keyboard_detected = True
                self.after(0, lambda: self._update_kb_status(device_id))
            except Exception as e:
                self.after(0, lambda: self.status_var.set(f'Detection failed: {e}'))
            finally:
                self._detecting = False
                self.after(0, lambda: self.detect_kb_btn.config(
                    text='🔍 Detect Keyboard', state='normal'
                ))
        
        thread = threading.Thread(target=detect, daemon=True)
        thread.start()
    
    def _update_kb_status(self, device_id):
        """Update keyboard status after detection."""
        self.kb_id_label.config(text=f'Device ID: {device_id}', fg=Theme.COLORS['success'])
        self.kb_status_label.config(text='✅ Keyboard:')
        self.status_var.set('')
        self._check_can_save()
    
    def _detect_mouse(self):
        """Start mouse detection."""
        if self._detecting:
            return
        
        self._detecting = True
        self.detect_mouse_btn.config(text='Waiting for click...', state='disabled')
        self.status_var.set('Click any mouse button...')
        
        def detect():
            try:
                import interception
                device_id = interception.listen_to_mouse()
                self._mouse_id = device_id
                self._mouse_detected = True
                self.after(0, lambda: self._update_mouse_status(device_id))
            except Exception as e:
                self.after(0, lambda: self.status_var.set(f'Detection failed: {e}'))
            finally:
                self._detecting = False
                self.after(0, lambda: self.detect_mouse_btn.config(
                    text='🔍 Detect Mouse', state='normal'
                ))
        
        thread = threading.Thread(target=detect, daemon=True)
        thread.start()
    
    def _update_mouse_status(self, device_id):
        """Update mouse status after detection."""
        self.mouse_id_label.config(text=f'Device ID: {device_id}', fg=Theme.COLORS['success'])
        self.mouse_status_label.config(text='✅ Mouse:')
        self.status_var.set('')
        self._check_can_save()
    
    def _check_can_save(self):
        """Enable save button if both devices are detected."""
        if self._keyboard_detected and self._mouse_detected:
            self.save_btn.config(state='normal')
            self.status_var.set('Both devices detected! Click Save & Continue.')
    
    def _use_defaults(self):
        """Use default device IDs without detection."""
        from src.common.vkeys import DEFAULT_KEYBOARD_DEVICE, DEFAULT_MOUSE_DEVICE
        self._keyboard_id = DEFAULT_KEYBOARD_DEVICE
        self._mouse_id = DEFAULT_MOUSE_DEVICE
        self._apply_and_save()
        self.destroy()
    
    def _show_manual_entry(self):
        """Show manual entry dialog."""
        dialog = ManualDeviceEntryDialog(self)
        self.wait_window(dialog)
        if dialog.result:
            self._keyboard_id, self._mouse_id = dialog.result
            self._apply_and_save()
            self.destroy()
    
    def _save_and_close(self):
        """Save detected devices and close dialog."""
        if not self._keyboard_detected or not self._mouse_detected:
            self.status_var.set('Please detect both devices first.')
            return
        
        self._apply_and_save()
        self.destroy()
    
    def _apply_and_save(self):
        """Apply device settings and save to config."""
        import interception
        from src.common import vkeys
        
        # Apply to interception
        if self._keyboard_id:
            interception.inputs.keyboard = int(self._keyboard_id)
            os.environ['KDEVICE'] = str(self._keyboard_id)
        if self._mouse_id:
            interception.inputs.mouse = int(self._mouse_id)
            os.environ['MDEVICE'] = str(self._mouse_id)
        
        # Update .env file
        self._update_env_file()
        
        # Save device config
        config = {
            'mode': DEVICE_MODE_AUTO,
            'keyboard_id': self._keyboard_id,
            'mouse_id': self._mouse_id,
            'configured': True
        }
        save_device_config(config)
        
        # Mark as configured
        vkeys.devices_configured = True
        
        print(f"[✓] Device configuration saved: keyboard={self._keyboard_id}, mouse={self._mouse_id}")
    
    def _update_env_file(self):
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
                env_lines[i] = f'KDEVICE={self._keyboard_id}\n'
                kdevice_found = True
            elif line.startswith('MDEVICE='):
                env_lines[i] = f'MDEVICE={self._mouse_id}\n'
                mdevice_found = True
        
        if not kdevice_found and self._keyboard_id:
            env_lines.append(f'KDEVICE={self._keyboard_id}\n')
        if not mdevice_found and self._mouse_id:
            env_lines.append(f'MDEVICE={self._mouse_id}\n')
        
        with open(env_path, 'w') as f:
            f.writelines(env_lines)


class ManualDeviceEntryDialog(Toplevel):
    """Dialog for manually entering device IDs."""
    
    def __init__(self, parent):
        super().__init__(parent)
        
        self.title('Manual Device Entry')
        self.configure(bg=Theme.COLORS['bg'])
        self.transient(parent)
        self.grab_set()
        
        self.result = None
        
        # Center
        width, height = 300, 180
        x = (self.winfo_screenwidth() - width) // 2
        y = (self.winfo_screenheight() - height) // 2
        self.geometry(f'{width}x{height}+{x}+{y}')
        self.resizable(False, False)
        
        self._create_ui()
    
    def _create_ui(self):
        """Create the dialog UI."""
        content = tk.Frame(self, bg=Theme.COLORS['bg'], padx=20, pady=15)
        content.pack(fill='both', expand=True)
        
        # Keyboard
        kb_frame = tk.Frame(content, bg=Theme.COLORS['bg'])
        kb_frame.pack(fill='x', pady=(0, 10))
        
        tk.Label(
            kb_frame,
            text='Keyboard ID:',
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            width=12,
            anchor='w'
        ).pack(side='left')
        
        self.kb_var = tk.StringVar(value='1')
        tk.Entry(
            kb_frame,
            textvariable=self.kb_var,
            width=10,
            bg=Theme.COLORS['bg_input'],
            fg=Theme.COLORS['text'],
            insertbackground=Theme.COLORS['text'],
            font=Theme.FONTS['default']
        ).pack(side='left')
        
        # Mouse
        mouse_frame = tk.Frame(content, bg=Theme.COLORS['bg'])
        mouse_frame.pack(fill='x', pady=(0, 15))
        
        tk.Label(
            mouse_frame,
            text='Mouse ID:',
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            width=12,
            anchor='w'
        ).pack(side='left')
        
        self.mouse_var = tk.StringVar(value='11')
        tk.Entry(
            mouse_frame,
            textvariable=self.mouse_var,
            width=10,
            bg=Theme.COLORS['bg_input'],
            fg=Theme.COLORS['text'],
            insertbackground=Theme.COLORS['text'],
            font=Theme.FONTS['default']
        ).pack(side='left')
        
        # Info
        tk.Label(
            content,
            text='Common values: Keyboard=1, Mouse=11\nYour system may differ.',
            bg=Theme.COLORS['bg'],
            fg=Theme.COLORS['text_secondary'],
            font=Theme.FONTS['small'],
            justify='left'
        ).pack(anchor='w', pady=(0, 15))
        
        # Buttons
        btn_frame = tk.Frame(content, bg=Theme.COLORS['bg'])
        btn_frame.pack(fill='x')
        
        tk.Button(
            btn_frame,
            text='Cancel',
            command=self.destroy,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            borderwidth=0,
            padx=15,
            pady=5
        ).pack(side='left')
        
        tk.Button(
            btn_frame,
            text='Save',
            command=self._save,
            bg=Theme.COLORS['accent'],
            fg=Theme.COLORS['text'],
            borderwidth=0,
            padx=15,
            pady=5
        ).pack(side='right')
    
    def _save(self):
        """Validate and save."""
        kb = self.kb_var.get().strip()
        mouse = self.mouse_var.get().strip()
        
        if not kb.isdigit() or not mouse.isdigit():
            messagebox.showerror('Invalid Input', 'Device IDs must be numbers')
            return
        
        self.result = (int(kb), int(mouse))
        self.destroy()
    """
    Panel for configuring Interception device IDs.
    
    Allows users to:
    - View current device IDs
    - Manually enter device IDs
    - Detect devices by pressing keys/clicking
    - Save settings to .env file
    
    Args:
        parent: Parent widget
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Device Settings', **kwargs)
        
        # Load current values from environment
        self._keyboard_id = os.getenv('KDEVICE', '')
        self._mouse_id = os.getenv('MDEVICE', '')
        
        # Main container
        container = tk.Frame(self, bg=Theme.COLORS['bg_secondary'])
        container.pack(fill='x', padx=10, pady=10)
        
        # Keyboard device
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
            text='Detect',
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
        
        # Mouse device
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
            text='Detect',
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
        
        # Recalibrate button - opens full setup dialog
        recalibrate_btn = tk.Button(
            btn_frame,
            text='🔄 Recalibrate',
            command=self._open_setup_dialog,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=10,
            pady=5,
            font=Theme.FONTS['small'],
            cursor='hand2'
        )
        recalibrate_btn.pack(side='left')
        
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
        
        # Detection state
        self._detecting = False
    
    def _detect_keyboard(self):
        """Start keyboard device detection."""
        if self._detecting:
            return
        
        self._detecting = True
        self.status_var.set('Press any key to detect keyboard...')
        self.detect_kb_btn.config(state='disabled')
        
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
                self.detect_kb_btn.config(state='normal')
        
        thread = threading.Thread(target=detect, daemon=True)
        thread.start()
    
    def _detect_mouse(self):
        """Start mouse device detection."""
        if self._detecting:
            return
        
        self._detecting = True
        self.status_var.set('Click any mouse button to detect mouse...')
        self.detect_mouse_btn.config(state='disabled')
        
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
                self.detect_mouse_btn.config(state='normal')
        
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
        env_path = '.env'
        env_lines = []
        
        # Read existing .env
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
        
        # Write back
        with open(env_path, 'w') as f:
            f.writelines(env_lines)
        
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
        except Exception as e:
            self.status_var.set(f'Saved, but apply failed: {e}')
    
    def _open_setup_dialog(self):
        """Open the full device setup dialog for recalibration."""
        # Get root window
        root = self.winfo_toplevel()
        dialog = DeviceSetupDialog(root)
        root.wait_window(dialog)
        
        # Refresh our values after dialog closes
        self._keyboard_id = os.getenv('KDEVICE', '')
        self._mouse_id = os.getenv('MDEVICE', '')
        self.keyboard_var.set(self._keyboard_id)
        self.mouse_var.set(self._mouse_id)
        self.status_var.set('Device IDs updated from recalibration.')
