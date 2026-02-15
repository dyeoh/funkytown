"""
Status Display Component.

Shows the current bot status including:
- Loaded command book name
- Active routine name  
- Current bot state (enabled/disabled/etc)
- Preset buttons for quick configuration switching

The component is styled with the dark theme and scales for high DPI displays.
"""

import tkinter as tk
import os
from src.gui.interfaces import LabelFrame, Frame
from src.common import config, utils
from src.common.bot_state import BotState
from tkinter.messagebox import askyesno
from src.gui.theme import Theme


class Status(LabelFrame):
    """
    Panel displaying current bot status and preset quick-load buttons.
    
    Shows three status fields:
    - Command Book: The currently loaded command book
    - Routine: The currently loaded routine file
    - Bot State: Current operational state
    
    Also provides numbered preset buttons (1-4) for quickly loading
    predefined command book and routine combinations from environment
    variables.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    
    Attributes:
        curr_cb (tk.StringVar): Current command book name
        curr_routine (tk.StringVar): Current routine name
        curr_bot_state (tk.StringVar): Current bot state
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Status', **kwargs)

        # Configure grid for centered content
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(3, weight=1)

        # Status display variables
        self.curr_cb = tk.StringVar()
        self.curr_routine = tk.StringVar()
        self.curr_bot_state = tk.StringVar(value=config.state_manager.state.value)

        # ----- Command Book Row -----
        self.cb_label = tk.Label(self, text='Command Book:')
        Theme.apply_to_label(self.cb_label)
        self.cb_label.grid(row=0, column=1, 
                          padx=Theme.PADDING['small'], 
                          pady=(Theme.PADDING['small'], 0), 
                          sticky=tk.E)
        
        self.cb_entry = tk.Entry(self, textvariable=self.curr_cb, state=tk.DISABLED)
        Theme.apply_to_entry(self.cb_entry, disabled=True)
        self.cb_entry.grid(row=0, column=2, 
                          padx=(0, Theme.PADDING['small']), 
                          pady=(Theme.PADDING['small'], 0), 
                          sticky=tk.EW)

        # ----- Routine Row -----
        self.r_label = tk.Label(self, text='Routine:')
        Theme.apply_to_label(self.r_label)
        self.r_label.grid(row=1, column=1, 
                         padx=Theme.PADDING['small'], 
                         pady=(0, Theme.PADDING['small']), 
                         sticky=tk.E)
        
        self.r_entry = tk.Entry(self, textvariable=self.curr_routine, state=tk.DISABLED)
        Theme.apply_to_entry(self.r_entry, disabled=True)
        self.r_entry.grid(row=1, column=2, 
                         padx=(0, Theme.PADDING['small']), 
                         pady=(0, Theme.PADDING['small']), 
                         sticky=tk.EW)

        # ----- Bot State Row -----
        self.state_label = tk.Label(self, text='Bot State:')
        Theme.apply_to_label(self.state_label)
        self.state_label.grid(row=2, column=1, 
                             padx=Theme.PADDING['small'], 
                             pady=(0, Theme.PADDING['small']), 
                             sticky=tk.E)
        
        self.state_entry = tk.Entry(self, textvariable=self.curr_bot_state, state=tk.DISABLED)
        Theme.apply_to_entry(self.state_entry, disabled=True)
        self.state_entry.grid(row=2, column=2, 
                             padx=(0, Theme.PADDING['small']), 
                             pady=(0, Theme.PADDING['small']), 
                             sticky=tk.EW)

        # ----- Preset Buttons -----
        self._create_preset_buttons()

        # Subscribe to bot state changes
        config.state_manager.add_listener(self.set_bot_state)

    def _create_preset_buttons(self):
        """Create numbered preset buttons for quick configuration loading."""
        self.button_frame = Frame(self)
        self.button_frame.grid(row=3, column=1, columnspan=2, 
                              pady=(Theme.PADDING['small'], Theme.PADDING['medium']))
        
        # Check environment variables for each preset
        presets = [
            (1, os.getenv('CMD_BOOK_1'), os.getenv('ROUTINE_1')),
            (2, os.getenv('CMD_BOOK_2'), os.getenv('ROUTINE_2')),
            (3, os.getenv('CMD_BOOK_3'), os.getenv('ROUTINE_3')),
            (4, os.getenv('CMD_BOOK_4'), os.getenv('ROUTINE_4')),
        ]
        
        for num, cmd_book, routine in presets:
            btn = tk.Button(
                self.button_frame, 
                text=str(num), 
                command=utils.async_callback(self, lambda n=num: self._load_preset(n)),
                width=3
            )
            Theme.apply_to_button(btn, secondary=True)
            btn.pack(side=tk.LEFT, padx=Theme.PADDING['small'])
            
            # Disable button if environment variables not set
            if not cmd_book or not routine:
                btn.config(state=tk.DISABLED)
            
            # Store reference
            setattr(self, f'button{num}', btn)

    def set_cb(self, string):
        """
        Update the displayed command book name.
        
        Args:
            string: The command book name to display
        """
        self.curr_cb.set(string)

    def set_routine(self, string):
        """
        Update the displayed routine name.
        
        Args:
            string: The routine name to display
        """
        self.curr_routine.set(string)

    def set_bot_state(self, state):
        """
        Update the displayed bot state.
        
        Args:
            state: BotState enum value or string to display
        """
        self.curr_bot_state.set(state.value if hasattr(state, 'value') else str(state))

    @utils.run_if_disabled('\n[!] Cannot load presets while Auto Maple is enabled')
    def _load_preset(self, preset_num):
        """
        Load command book and routine based on environment variables.
        
        Reads CMD_BOOK_N, ROUTINE_N, and AUTO_ARDENT_ENABLED_N environment
        variables where N is the preset number (1-4).
        
        Args:
            preset_num: The preset number to load (1-4)
        """
        cmd_book_var = f'CMD_BOOK_{preset_num}'
        routine_var = f'ROUTINE_{preset_num}'
        auto_ardent_var = f'AUTO_ARDENT_ENABLED_{preset_num}'
        config.current_preset = preset_num
        
        cmd_book = os.getenv(cmd_book_var)
        routine = os.getenv(routine_var)
        auto_ardent_enabled = os.getenv(auto_ardent_var, '').lower() in ('true', '1', 'yes', 'on')
        
        if not cmd_book or not routine:
            return
            
        # Check if current routine has unsaved changes
        if config.routine.dirty:
            if not askyesno(
                title=f'Load Preset {preset_num}',
                message='The current routine has unsaved changes. '
                        'Would you like to proceed anyways?',
                icon='warning'
            ):
                return
        
        # Load command book
        cmd_book_path = os.path.join(config.RESOURCES_DIR, 'command_books', f'{cmd_book}.py')
        if os.path.exists(cmd_book_path):
            config.bot.load_commands(cmd_book_path)
            
            # Load routine after command book is loaded
            routine_dir = os.path.join(config.RESOURCES_DIR, 'routines', cmd_book)
            routine_path = os.path.join(routine_dir, f'{routine}.csv')
            
            if os.path.exists(routine_path):
                config.routine.load(routine_path)
            else:
                print(f"[!] Routine file not found: {routine_path}")
                
            # Set Auto-Ardent setting based on environment variable
            auto_change = config.gui.settings.auto
            
            # Update the backend settings
            auto_change.auto_change_settings.set('Auto-Ardent', auto_ardent_enabled)
            
            # Update the UI checkbox
            auto_change.auto_ardent.set(auto_ardent_enabled)
            
            # If auto-ardent is enabled, deselect auto-cc
            if auto_ardent_enabled:
                auto_change.cc_checkbox.deselect()
                
            # Save the configuration
            auto_change.auto_change_settings.save_config()
            
            print(f"[~] Set Auto-Ardent to {auto_ardent_enabled} for preset {preset_num}")
            
        else:
            print(f"[!] Command book file not found: {cmd_book_path}")
