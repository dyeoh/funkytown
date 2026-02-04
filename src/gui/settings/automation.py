import time
import tkinter as tk
from src.gui.interfaces import LabelFrame, Frame
from src.common.interfaces import Configurable
from src.common import config

class Automation(LabelFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Automation', **kwargs)

        self.auto_change_settings = AutoChangeSettings('auto')
        self.auto_ardent = tk.BooleanVar(value=self.auto_change_settings.get('Auto-Ardent'))
        self.auto_cc = tk.BooleanVar(value=self.auto_change_settings.get('Auto-CC'))
        self.stop_on_max = tk.BooleanVar(value=self.auto_change_settings.get('Stop on Max Meso'))
        self.swap_char = tk.BooleanVar(value=self.auto_change_settings.get('Swap Character on Max Meso'))
        self.ignore_automation = tk.BooleanVar(value=self.auto_change_settings.get('Ignore Automation'))
        self.swap_to_first = tk.BooleanVar(value=self.auto_change_settings.get('Swap to First Character at Midnight'))
        self.stage_fright = tk.BooleanVar(value=self.auto_change_settings.get('Stage Fright'))
        
        # Initialize global config with saved value
        config.stage_fright = self.stage_fright.get()

        auto_row = Frame(self)
        auto_row.pack(side=tk.TOP, fill='x', expand=True, pady=5, padx=5)
        self.ardent_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.auto_ardent,
            text='Auto-Ardent',
            command=self._on_ardent
        )
        self.ardent_checkbox.pack()
        self.cc_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.auto_cc,
            text='Auto-CC',
            command=self._on_cc
        )
        self.cc_checkbox.pack()
        self.stop_on_max_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.stop_on_max,
            text='Stop on Max Meso',
            command=self._on_stop_on_max_meso
        )
        self.stop_on_max_checkbox.pack()
        self.swap_char_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.swap_char,
            text='Swap Character on Max Meso',
            command=self._on_swap_char_on_max_meso
        )
        self.swap_char_checkbox.pack()

        self.ignore_automation_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.ignore_automation,
            text='Ignore Automation past 8pm for Preset 1',
            command=self._on_ignore_automation
        )
        self.ignore_automation_checkbox.pack()

        self.swap_to_first_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.swap_to_first,
            text='Swap to First Character at Midnight',
            command=self._on_swap_to_first
        )
        self.swap_to_first_checkbox.pack()
        
        self.stage_fright_checkbox = tk.Checkbutton(
            auto_row,
            variable=self.stage_fright,
            text='Stage Fright (random delays)',
            command=self._on_stage_fright
        )
        self.stage_fright_checkbox.pack()

    def _on_ardent(self):
        auto_ardent = self.auto_ardent.get()
        self.auto_change_settings.set('Auto-Ardent', auto_ardent)
        if(auto_ardent):
            self.cc_checkbox.deselect()
        self.auto_change_settings.save_config()

    def _on_cc(self):
        auto_cc = self.auto_cc.get()
        self.auto_change_settings.set('Auto-CC', auto_cc)
        if(auto_cc):
            self.ardent_checkbox.deselect()
        self.auto_change_settings.save_config()

    def _on_stop_on_max_meso(self):
        stop_on_max = self.stop_on_max.get()
        self.auto_change_settings.set('Stop on Max Meso', stop_on_max)
        #if stop on max meso is disabled, swap character must be disabled
        if(not stop_on_max):
            self.swap_char_checkbox.deselect()
        self.auto_change_settings.save_config()

    def _on_swap_char_on_max_meso(self):
        swap_char = self.swap_char.get()
        self.auto_change_settings.set('Swap Character on Max Meso', swap_char)
        #swap character requires stop on max meso to be enabled
        if(swap_char):
            self.stop_on_max_checkbox.select()
        self.auto_change_settings.save_config()

    def _on_ignore_automation(self):
        ignore_automation = self.ignore_automation.get()
        self.auto_change_settings.set('Ignore Automation', ignore_automation)
        self.auto_change_settings.save_config()
    
    def _on_swap_to_first(self):
        swap_to_first = self.swap_to_first.get()
        self.auto_change_settings.set('Swap to First Character at Midnight', swap_to_first)
        self.auto_change_settings.save_config()
    
    def _on_stage_fright(self):
        stage_fright = self.stage_fright.get()
        self.auto_change_settings.set('Stage Fright', stage_fright)
        config.stage_fright = stage_fright  # Update global config
        self.auto_change_settings.save_config()
    
    def check_ignore_automation(self):
        current_sg_hour = (time.gmtime(time.time() + 8 * 3600).tm_hour)
        if self.ignore_automation.get() and config.current_preset == 1 and current_sg_hour >= 20:
            return True
        return False
    
    def check_swap_to_first(self):
        current_sg_time = time.gmtime(time.time() + 8 * 3600)
        current_sg_hour = current_sg_time.tm_hour
        current_sg_minute = current_sg_time.tm_min
        if self.swap_to_first.get() and config.current_preset != 1 and current_sg_hour == 0 and current_sg_minute > 1:
            print(f"Swapping from {config.current_preset} to first")
            return True
        return False

class AutoChangeSettings(Configurable):
    DEFAULT_CONFIG = {
        'Auto-Ardent': False,
        'Auto-CC': False,
        'Stop on Max Meso': False,
        'Swap Character on Max Meso': False,
        'Ignore Automation': True,
        'Swap to First Character at Midnight': False,
        'Stage Fright': False
    }

    def get(self, key):
        return self.config[key]

    def set(self, key, value):
        assert key in self.config
        self.config[key] = value
        if value == True:
            if key == "Auto-Ardent":
                self.config["Auto-CC"] = False
            if key == "Auto-CC":
                self.config["Auto-Ardent"] = False
            #swap character requires stop on max meso to be enabled
            if key == "Swap Character on Max Meso":
                self.config["Stop on Max Meso"] = True
        if value == False:
            #if stop on max meso is disabled, swap character must be disabled
            if key == "Stop on Max Meso":
                self.config["Swap Character on Max Meso"] = False