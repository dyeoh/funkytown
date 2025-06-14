import tkinter as tk
from src.gui.interfaces import LabelFrame, Frame
from src.common.interfaces import Configurable


class AutoChange(LabelFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Auto Change', **kwargs)

        self.auto_change_settings = AutoChangeSettings('auto')
        self.auto_ardent = tk.BooleanVar(value=self.auto_change_settings.get('Auto-Ardent'))
        self.auto_cc = tk.BooleanVar(value=self.auto_change_settings.get('Auto-CC'))
        # self.num_pets = tk.IntVar(value=self.auto_change_settings.get('Num pets'))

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


class AutoChangeSettings(Configurable):
    DEFAULT_CONFIG = {
        'Auto-Ardent': False,
        'Auto-CC': False,
    }

    def get(self, key):
        return self.config[key]

    def set(self, key, value):
        assert key in self.config
        self.config[key] = value
        if value == True:
            if key == "Auto-Ardent":
                self.config["Auto-CC"] = False
            else:
                self.config["Auto-Ardent"] = False
