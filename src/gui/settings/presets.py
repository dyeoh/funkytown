"""Preset management settings panel.

Provides dropdown selectors for command book, routine, and auto-ardent toggle
for each preset slot (1-4). Reads/writes to local_settings.
"""

import tkinter as tk
from tkinter import ttk

from src.common.local_settings import local_settings
from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme


class Presets(LabelFrame):
    """Settings panel for managing character presets (1-4).

    Each preset has:
    - Command book dropdown (scanned from resources/command_books/)
    - Routine dropdown (scanned from resources/routines/<book>/)
    - Auto-Ardent checkbox
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Presets', **kwargs)

        self._command_books = local_settings.list_available_command_books()
        self._preset_widgets = {}

        for n in range(1, 5):
            self._create_preset_row(n)

    def _create_preset_row(self, n: int):
        """Create UI row for preset N."""
        row = n - 1
        preset = local_settings.get_preset(n) or {}

        # Label
        label = tk.Label(self, text=f'Preset {n}:')
        Theme.apply_to_label(label)
        label.grid(row=row, column=0, padx=Theme.PADDING['small'],
                   pady=Theme.PADDING['small'], sticky=tk.E)

        # Command book dropdown
        cb_var = tk.StringVar(value=preset.get('command_book', ''))
        cb_dropdown = ttk.Combobox(
            self, textvariable=cb_var, values=[''] + self._command_books,
            state='readonly', width=14,
        )
        cb_dropdown.grid(row=row, column=1, padx=2, pady=Theme.PADDING['small'])
        cb_dropdown.bind('<<ComboboxSelected>>', lambda e, num=n, var=cb_var: self._on_book_change(num, var))

        # Routine dropdown
        r_var = tk.StringVar(value=preset.get('routine', ''))
        routines = local_settings.list_available_routines(cb_var.get()) if cb_var.get() else []
        r_dropdown = ttk.Combobox(
            self, textvariable=r_var, values=[''] + routines,
            state='readonly', width=22,
        )
        r_dropdown.grid(row=row, column=2, padx=2, pady=Theme.PADDING['small'])
        r_dropdown.bind('<<ComboboxSelected>>', lambda e, num=n: self._save_preset(num))

        # Auto-Ardent checkbox
        aa_var = tk.BooleanVar(value=preset.get('auto_ardent', False))
        aa_check = tk.Checkbutton(self, text='Ardent', variable=aa_var,
                                  command=lambda num=n: self._save_preset(num))
        Theme.apply_to_label(aa_check)
        aa_check.grid(row=row, column=3, padx=Theme.PADDING['small'],
                      pady=Theme.PADDING['small'])

        self._preset_widgets[n] = {
            'cb_var': cb_var, 'cb_dropdown': cb_dropdown,
            'r_var': r_var, 'r_dropdown': r_dropdown,
            'aa_var': aa_var,
        }

    def _on_book_change(self, n: int, cb_var: tk.StringVar):
        """Update routine dropdown when command book changes."""
        book = cb_var.get()
        widgets = self._preset_widgets[n]
        routines = local_settings.list_available_routines(book) if book else []
        widgets['r_dropdown']['values'] = [''] + routines
        widgets['r_var'].set('')
        self._save_preset(n)

    def _save_preset(self, n: int):
        """Save preset N to local settings."""
        widgets = self._preset_widgets[n]
        cmd_book = widgets['cb_var'].get()
        routine = widgets['r_var'].get()
        auto_ardent = widgets['aa_var'].get()

        if cmd_book and routine:
            local_settings.set_preset(n, cmd_book, routine, auto_ardent)
        else:
            local_settings.set(f'presets.{n}', None)
        local_settings.save()
