import tkinter as tk
import os
from src.gui.interfaces import LabelFrame
from src.common import config, utils
from src.common.bot_state import BotState
from tkinter.messagebox import askyesno


class Status(LabelFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Status', **kwargs)

        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(3, weight=1)

        self.curr_cb = tk.StringVar()
        self.curr_routine = tk.StringVar()
        self.curr_bot_state = tk.StringVar(value=config.state_manager.state.value)

        self.cb_label = tk.Label(self, text='Command Book:')
        self.cb_label.grid(row=0, column=1, padx=5, pady=(5, 0), sticky=tk.E)
        self.cb_entry = tk.Entry(self, textvariable=self.curr_cb, state=tk.DISABLED)
        self.cb_entry.grid(row=0, column=2, padx=(0, 5), pady=(5, 0), sticky=tk.EW)

        self.r_label = tk.Label(self, text='Routine:')
        self.r_label.grid(row=1, column=1, padx=5, pady=(0, 5), sticky=tk.E)
        self.r_entry = tk.Entry(self, textvariable=self.curr_routine, state=tk.DISABLED)
        self.r_entry.grid(row=1, column=2, padx=(0, 5), pady=(0, 5), sticky=tk.EW)

        self.state_label = tk.Label(self, text='Bot State:')
        self.state_label.grid(row=2, column=1, padx=5, pady=(0, 5), sticky=tk.E)
        self.state_entry = tk.Entry(self, textvariable=self.curr_bot_state, state=tk.DISABLED)
        self.state_entry.grid(row=2, column=2, padx=(0, 5), pady=(0, 5), sticky=tk.EW)

        # Add three new buttons labeled 1, 2, 3 under Routine
        self.button_frame = tk.Frame(self)
        self.button_frame.grid(row=3, column=1, columnspan=2, pady=(5, 10))
        
        # Check environment variables and disable buttons if missing
        cmd_book_1 = os.getenv('CMD_BOOK_1')
        routine_1 = os.getenv('ROUTINE_1')
        cmd_book_2 = os.getenv('CMD_BOOK_2')
        routine_2 = os.getenv('ROUTINE_2')
        cmd_book_3 = os.getenv('CMD_BOOK_3')
        routine_3 = os.getenv('ROUTINE_3')
        cmd_book_4 = os.getenv('CMD_BOOK_4')
        routine_4 = os.getenv('ROUTINE_4')
        
        self.button1 = tk.Button(self.button_frame, text='1', command=utils.async_callback(self, lambda: self._load_preset(1)))
        self.button1.pack(side=tk.LEFT, padx=5)
        if not cmd_book_1 or not routine_1:
            self.button1.config(state=tk.DISABLED)
            
        self.button2 = tk.Button(self.button_frame, text='2', command=utils.async_callback(self, lambda: self._load_preset(2)))
        self.button2.pack(side=tk.LEFT, padx=5)
        if not cmd_book_2 or not routine_2:
            self.button2.config(state=tk.DISABLED)
            
        self.button3 = tk.Button(self.button_frame, text='3', command=utils.async_callback(self, lambda: self._load_preset(3)))
        self.button3.pack(side=tk.LEFT, padx=5)
        if not cmd_book_3 or not routine_3:
            self.button3.config(state=tk.DISABLED)
            
        self.button4 = tk.Button(self.button_frame, text='4', command=utils.async_callback(self, lambda: self._load_preset(4)))
        self.button4.pack(side=tk.LEFT, padx=5)
        if not cmd_book_4 or not routine_4:
            self.button4.config(state=tk.DISABLED)

    def set_cb(self, string):
        self.curr_cb.set(string)

    def set_routine(self, string):
        self.curr_routine.set(string)

    def set_bot_state(self, state):
        self.curr_bot_state.set(state.value if hasattr(state, 'value') else str(state))

    @utils.run_if_disabled('\n[!] Cannot load presets while Auto Maple is enabled')
    def _load_preset(self, preset_num):
        """Load command book and routine based on environment variables for the given preset number."""
        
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
            if not askyesno(title=f'Load Preset {preset_num}',
                            message='The current routine has unsaved changes. '
                                    'Would you like to proceed anyways?',
                            icon='warning'):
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
