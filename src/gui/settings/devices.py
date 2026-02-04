"""
Device Settings Panel - Configure Interception Device IDs.

This module provides a GUI panel for configuring keyboard and mouse
device IDs used by the Interception driver. Users can manually enter
IDs or use the detect feature to find their devices.
"""

import os
import tkinter as tk
from tkinter import messagebox
import threading
from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme


class DeviceSettings(LabelFrame):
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
