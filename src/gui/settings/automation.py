"""
Automation Settings Component.

Provides toggle controls for various automation features:
- Auto-Ardent: Automatic Ardent mill handling
- Auto-CC: Automatic channel change
- Stop on Max Meso: Pause when meso cap reached
- Swap Character: Auto-switch characters at meso cap
- Ignore Automation: Disable automation during certain hours
- Stage Fright: Add random delays to appear more human-like

Settings are persisted to a configuration file.
"""

import time
import tkinter as tk
from src.gui.interfaces import LabelFrame, Frame
from src.common.interfaces import Configurable
from src.common import config
from src.gui.theme import Theme


class Automation(LabelFrame):
    """
    Panel with toggles for automation features.
    
    Each toggle corresponds to a different automation behavior that
    can be enabled or disabled. Settings are automatically saved
    when changed.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    
    Attributes:
        auto_ardent (tk.BooleanVar): Auto-Ardent toggle state
        auto_cc (tk.BooleanVar): Auto-CC toggle state
        stop_on_max (tk.BooleanVar): Stop on Max Meso toggle state
        swap_char (tk.BooleanVar): Swap Character toggle state
        ignore_automation (tk.BooleanVar): Ignore Automation toggle state
        stage_fright (tk.BooleanVar): Stage Fright toggle state
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Automation', **kwargs)

        # Load saved settings
        self.auto_change_settings = AutoChangeSettings('auto')
        
        # Initialize state variables from saved settings
        self.auto_ardent = tk.BooleanVar(value=self.auto_change_settings.get('Auto-Ardent'))
        self.auto_cc = tk.BooleanVar(value=self.auto_change_settings.get('Auto-CC'))
        self.stop_on_max = tk.BooleanVar(value=self.auto_change_settings.get('Stop on Max Meso'))
        self.swap_char = tk.BooleanVar(value=self.auto_change_settings.get('Swap Character on Max Meso'))
        self.ignore_automation = tk.BooleanVar(value=self.auto_change_settings.get('Ignore Automation'))
        self.swap_to_first = tk.BooleanVar(value=self.auto_change_settings.get('Swap to First Character at Midnight'))
        self.stage_fright = tk.BooleanVar(value=self.auto_change_settings.get('Stage Fright'))
        self.rune_solver_mode = tk.StringVar(value=self.auto_change_settings.get('Rune Solver Mode'))
        
        # Initialize global config with saved value
        config.stage_fright = self.stage_fright.get()

        # Create container for checkboxes
        auto_row = Frame(self)
        auto_row.pack(side=tk.TOP, fill='x', expand=True, 
                     pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])
        
        # ----- Auto-Ardent Toggle -----
        self.ardent_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.auto_ardent,
            text='Auto-Ardent',
            command=self._on_ardent
        )
        Theme.apply_to_checkbutton(self.ardent_checkbox)
        self.ardent_checkbox.pack()
        
        # ----- Auto-CC Toggle -----
        self.cc_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.auto_cc,
            text='Auto-CC',
            command=self._on_cc
        )
        Theme.apply_to_checkbutton(self.cc_checkbox)
        self.cc_checkbox.pack()
        
        # ----- Stop on Max Meso Toggle -----
        self.stop_on_max_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.stop_on_max,
            text='Stop on Max Meso',
            command=self._on_stop_on_max_meso
        )
        Theme.apply_to_checkbutton(self.stop_on_max_checkbox)
        self.stop_on_max_checkbox.pack()
        
        # ----- Swap Character Toggle -----
        self.swap_char_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.swap_char,
            text='Swap Character on Max Meso',
            command=self._on_swap_char_on_max_meso
        )
        Theme.apply_to_checkbutton(self.swap_char_checkbox)
        self.swap_char_checkbox.pack()

        # ----- Ignore Automation Toggle -----
        self.ignore_automation_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.ignore_automation,
            text='Ignore Automation past 8pm for Preset 1',
            command=self._on_ignore_automation
        )
        Theme.apply_to_checkbutton(self.ignore_automation_checkbox)
        self.ignore_automation_checkbox.pack()

        # ----- Swap to First Character Toggle -----
        self.swap_to_first_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.swap_to_first,
            text='Swap to First Character at Midnight',
            command=self._on_swap_to_first
        )
        Theme.apply_to_checkbutton(self.swap_to_first_checkbox)
        self.swap_to_first_checkbox.pack()
        
        # ----- Stage Fright Toggle -----
        self.stage_fright_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.stage_fright,
            text='Stage Fright (random delays)',
            command=self._on_stage_fright
        )
        Theme.apply_to_checkbutton(self.stage_fright_checkbox)
        self.stage_fright_checkbox.pack()

        # ----- Rune Solver Mode -----
        rune_row = Frame(self)
        rune_row.pack(side=tk.TOP, fill='x', expand=True,
                     pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])

        rune_label = tk.Label(rune_row, text='Rune Solver:')
        Theme.apply_to_label(rune_label)
        rune_label.pack(side=tk.LEFT, padx=(0, Theme.PADDING['large']))

        rune_radio_group = Frame(rune_row)
        rune_radio_group.pack(side=tk.LEFT)

        for value, label in [('api', 'API'), ('local', 'Local CV')]:
            radio = tk.Radiobutton(
                rune_radio_group,
                text=label,
                variable=self.rune_solver_mode,
                value=value,
                command=self._on_rune_solver_mode
            )
            Theme.apply_to_radiobutton(radio)
            radio.pack(side=tk.LEFT, padx=(0, Theme.PADDING['medium']))

    def _on_ardent(self):
        """Handle Auto-Ardent toggle change."""
        auto_ardent = self.auto_ardent.get()
        self.auto_change_settings.set('Auto-Ardent', auto_ardent)
        # Auto-Ardent and Auto-CC are mutually exclusive
        if auto_ardent:
            self.cc_checkbox.deselect()
        self.auto_change_settings.save_config()

    def _on_cc(self):
        """Handle Auto-CC toggle change."""
        auto_cc = self.auto_cc.get()
        self.auto_change_settings.set('Auto-CC', auto_cc)
        # Auto-CC and Auto-Ardent are mutually exclusive
        if auto_cc:
            self.ardent_checkbox.deselect()
        self.auto_change_settings.save_config()

    def _on_stop_on_max_meso(self):
        """Handle Stop on Max Meso toggle change."""
        stop_on_max = self.stop_on_max.get()
        self.auto_change_settings.set('Stop on Max Meso', stop_on_max)
        # Disabling this also disables swap character
        if not stop_on_max:
            self.swap_char_checkbox.deselect()
        self.auto_change_settings.save_config()

    def _on_swap_char_on_max_meso(self):
        """Handle Swap Character toggle change."""
        swap_char = self.swap_char.get()
        self.auto_change_settings.set('Swap Character on Max Meso', swap_char)
        # Enabling swap character requires stop on max meso
        if swap_char:
            self.stop_on_max_checkbox.select()
        self.auto_change_settings.save_config()

    def _on_ignore_automation(self):
        """Handle Ignore Automation toggle change."""
        ignore_automation = self.ignore_automation.get()
        self.auto_change_settings.set('Ignore Automation', ignore_automation)
        self.auto_change_settings.save_config()
    
    def _on_swap_to_first(self):
        """Handle Swap to First Character toggle change."""
        swap_to_first = self.swap_to_first.get()
        self.auto_change_settings.set('Swap to First Character at Midnight', swap_to_first)
        self.auto_change_settings.save_config()
    
    def _on_stage_fright(self):
        """Handle Stage Fright toggle change."""
        stage_fright = self.stage_fright.get()
        self.auto_change_settings.set('Stage Fright', stage_fright)
        config.stage_fright = stage_fright  # Update global config
        self.auto_change_settings.save_config()

    def _on_rune_solver_mode(self):
        """Handle Rune Solver Mode change."""
        mode = self.rune_solver_mode.get()
        self.auto_change_settings.set('Rune Solver Mode', mode)
        self.auto_change_settings.save_config()
        print(f"[Settings] Rune solver mode: {mode}")
    
    def check_ignore_automation(self):
        """
        Check if automation should be ignored based on time and preset.
        
        Returns:
            True if automation should be ignored (past 8pm SGT on preset 1)
        """
        current_sg_hour = time.gmtime(time.time() + 8 * 3600).tm_hour
        if self.ignore_automation.get() and config.current_preset == 1 and current_sg_hour >= 20:
            return True
        return False
    
    def check_swap_to_first(self):
        """
        Check if should swap to first character at midnight.
        
        Returns:
            True if should swap to first character (midnight SGT, not already on preset 1)
        """
        current_sg_time = time.gmtime(time.time() + 8 * 3600)
        current_sg_hour = current_sg_time.tm_hour
        current_sg_minute = current_sg_time.tm_min
        if self.swap_to_first.get() and config.current_preset != 1 and current_sg_hour == 0 and current_sg_minute > 1:
            print(f"Swapping from {config.current_preset} to first")
            return True
        return False


class AutoChangeSettings(Configurable):
    """
    Persistent configuration for automation settings.
    
    Stores toggle states to a file and loads them on startup.
    
    Attributes:
        DEFAULT_CONFIG: Default values for all settings
    """
    
    DEFAULT_CONFIG = {
        'Auto-Ardent': False,
        'Auto-CC': False,
        'Stop on Max Meso': False,
        'Swap Character on Max Meso': False,
        'Ignore Automation': True,
        'Swap to First Character at Midnight': False,
        'Stage Fright': False,
        'Rune Solver Mode': 'api'
    }

    def get(self, key):
        """Get a setting value by key."""
        return self.config[key]

    def set(self, key, value):
        """
        Set a setting value with validation.
        
        Handles mutual exclusivity between certain settings.
        
        Args:
            key: The setting name
            value: The new value
        """
        assert key in self.config
        self.config[key] = value
        
        # Handle mutual exclusivity
        if value == True:
            if key == "Auto-Ardent":
                self.config["Auto-CC"] = False
            if key == "Auto-CC":
                self.config["Auto-Ardent"] = False
            # Swap character requires stop on max meso
            if key == "Swap Character on Max Meso":
                self.config["Stop on Max Meso"] = True
        if value == False:
            # Disabling stop on max meso also disables swap character
            if key == "Stop on Max Meso":
                self.config["Swap Character on Max Meso"] = False