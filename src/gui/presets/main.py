"""
Presets Tab - Character Preset Management.

Standalone top-level tab for configuring the four character presets
(command book + routine + "Ardent on load" flag). Replaces the old
stacked panel that used to live inside the Settings tab.

Changes are explicit-save only: editing a row marks the tab dirty
(Save button enabled, tab title gets a trailing '*') instead of writing
to disk on every keystroke. Saving persists all complete rows, syncs the
Status panel's quick-load preset buttons, and clears the dirty state.

Also hosts a single live Auto-Ardent toggle that mirrors the Settings
tab's Automation panel checkbox, so the current run's Ardent behavior
can be flipped without leaving this tab.
"""

import tkinter as tk
from tkinter import ttk

from src.common import config
from src.common.local_settings import local_settings
from src.gui.interfaces import LabelFrame, Tab
from src.gui.settings.automation import AutoChangeSettings
from src.gui.theme import Theme

_PRESET_COUNT = 4
_TAB_TITLE = 'Presets'
_TAB_TITLE_DIRTY = 'Presets*'


class PresetsTab(Tab):
    """
    Standalone tab for managing character presets (1-4).

    Each preset row has:
    - Command book dropdown (scanned from resources/command_books/)
    - Routine dropdown (scanned from resources/routines/<book>/)
    - "Ardent on load" checkbox (applied when the preset is loaded)

    A single live Auto-Ardent checkbox at the top toggles the running
    bot's Automation setting immediately, independent of any preset.

    Args:
        parent: Parent ttk.Notebook widget
        **kwargs: Additional arguments passed to Tab

    Attributes:
        dirty (bool): Whether there are unsaved row edits
        preset_widgets (dict): preset number -> widget references
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, _TAB_TITLE, **kwargs)

        self._command_books = local_settings.list_available_command_books()
        self.preset_widgets = {}
        self.dirty = False

        self.columnconfigure(0, weight=1)
        self.columnconfigure(3, weight=1)

        self._create_control_bar()
        self._create_preset_rows()

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _create_control_bar(self):
        """Create the top bar: live Auto-Ardent toggle + Save button."""
        control_bar = tk.Frame(self)
        Theme.apply_to_frame(control_bar)
        control_bar.grid(row=0, column=0, columnspan=4, sticky=tk.EW,
                          padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])

        initial_ardent = self._read_current_auto_ardent()
        self.live_ardent_var = tk.BooleanVar(value=initial_ardent)
        self.live_ardent_checkbox = tk.Checkbutton(
            control_bar, text='Auto-Ardent (live)',
            variable=self.live_ardent_var,
            command=self._on_live_ardent_toggle,
        )
        Theme.apply_to_checkbutton(self.live_ardent_checkbox)
        self.live_ardent_checkbox.pack(side=tk.LEFT)

        self.save_button = tk.Button(control_bar, text='Save',
                                     command=self._on_save, takefocus=False)
        Theme.apply_to_button(self.save_button)
        self.save_button.pack(side=tk.RIGHT)
        self.save_button.config(state=tk.DISABLED)

        self.rows_frame = LabelFrame(self, 'Presets')
        self.rows_frame.grid(row=1, column=0, columnspan=4, sticky=tk.NSEW,
                              padx=Theme.PADDING['medium'], pady=(0, Theme.PADDING['medium']))

    def _create_preset_rows(self):
        """Create a row of widgets for each of the four presets."""
        for n in range(1, _PRESET_COUNT + 1):
            self._create_preset_row(n)

    def _create_preset_row(self, n: int):
        """Create UI row for preset N."""
        row = n - 1
        preset = local_settings.get_preset(n) or {}

        label = tk.Label(self.rows_frame, text=f'Preset {n}:')
        Theme.apply_to_label(label)
        label.grid(row=row, column=0, padx=Theme.PADDING['small'],
                   pady=Theme.PADDING['small'], sticky=tk.E)

        # Command book dropdown
        cb_var = tk.StringVar(value=preset.get('command_book', ''))
        cb_dropdown = ttk.Combobox(
            self.rows_frame, textvariable=cb_var, values=[''] + self._command_books,
            state='readonly', width=14,
        )
        cb_dropdown.grid(row=row, column=1, padx=2, pady=Theme.PADDING['small'])
        cb_dropdown.bind('<<ComboboxSelected>>',
                          lambda e, num=n, var=cb_var: self._on_book_change(num, var))

        # Routine dropdown
        r_var = tk.StringVar(value=preset.get('routine', ''))
        routines = local_settings.list_available_routines(cb_var.get()) if cb_var.get() else []
        r_dropdown = ttk.Combobox(
            self.rows_frame, textvariable=r_var, values=[''] + routines,
            state='readonly', width=22,
        )
        r_dropdown.grid(row=row, column=2, padx=2, pady=Theme.PADDING['small'])
        r_dropdown.bind('<<ComboboxSelected>>', lambda e: self._mark_dirty())

        # "Ardent on load" checkbox — applied when this preset is loaded,
        # distinct from the live Auto-Ardent toggle above.
        aa_var = tk.BooleanVar(value=preset.get('auto_ardent', False))
        aa_check = tk.Checkbutton(self.rows_frame, text='Ardent on load', variable=aa_var,
                                  command=self._mark_dirty)
        Theme.apply_to_checkbutton(aa_check)
        aa_check.grid(row=row, column=3, padx=Theme.PADDING['small'],
                      pady=Theme.PADDING['small'])

        self.preset_widgets[n] = {
            'cb_var': cb_var, 'cb_dropdown': cb_dropdown,
            'r_var': r_var, 'r_dropdown': r_dropdown,
            'aa_var': aa_var,
        }

    # ------------------------------------------------------------------
    # Row edit handlers
    # ------------------------------------------------------------------

    def _on_book_change(self, n: int, cb_var: tk.StringVar):
        """Update the routine dropdown when a preset's command book changes."""
        book = cb_var.get()
        widgets = self.preset_widgets[n]
        routines = local_settings.list_available_routines(book) if book else []
        widgets['r_dropdown']['values'] = [''] + routines
        widgets['r_var'].set('')
        self._mark_dirty()

    # ------------------------------------------------------------------
    # Dirty state
    # ------------------------------------------------------------------

    def _mark_dirty(self):
        """Flag unsaved edits: enable Save, show the '*' tab indicator."""
        if self.dirty:
            return
        self.dirty = True
        self.save_button.config(state=tk.NORMAL)
        self.parent.tab(self, text=_TAB_TITLE_DIRTY)

    def _mark_clean(self):
        """Clear the dirty flag after a successful save."""
        self.dirty = False
        self.save_button.config(state=tk.DISABLED)
        self.parent.tab(self, text=_TAB_TITLE)

    # ------------------------------------------------------------------
    # Save
    # ------------------------------------------------------------------

    def _on_save(self):
        """Validate and persist all complete preset rows.

        A row is only written if both command book and routine are set.
        Incomplete rows (one field filled, the other blank) are left
        untouched on disk and flagged — a preset is never silently
        deleted just because a field is blank.
        """
        incomplete = []
        for n, widgets in self.preset_widgets.items():
            book = widgets['cb_var'].get()
            routine = widgets['r_var'].get()
            ardent_on_load = widgets['aa_var'].get()

            if book and routine:
                local_settings.set_preset(n, book, routine, ardent_on_load)
                continue
            if book or routine:
                incomplete.append(n)

        local_settings.save()
        self._mark_clean()
        self._refresh_status_buttons()

        if incomplete:
            print(f"[Presets] Skipped incomplete preset row(s): {incomplete} "
                  "(need both a command book and a routine)")

    def _refresh_status_buttons(self):
        """Sync the Status panel's quick-load preset buttons after a save."""
        try:
            config.gui.view.status.refresh_preset_buttons()
        except AttributeError:
            pass

    # ------------------------------------------------------------------
    # Live Auto-Ardent toggle
    # ------------------------------------------------------------------

    def _read_current_auto_ardent(self) -> bool:
        """Read the current Auto-Ardent value for the checkbox's initial state.

        Prefers the live Automation panel's setting if it's already been
        constructed; otherwise falls back to the persisted value, since
        this tab may be built before the Settings tab exists.
        """
        auto = self._live_automation_panel()
        if auto is not None:
            return auto.auto_ardent.get()
        return AutoChangeSettings('auto').get('Auto-Ardent')

    def _live_automation_panel(self):
        """Return the running Automation settings panel, or None if not ready yet."""
        settings = getattr(config.gui, 'settings', None)
        return getattr(settings, 'auto', None)

    def _on_live_ardent_toggle(self):
        """Toggle the live Auto-Ardent setting the bot reads each loop.

        Mirrors Automation._on_ardent: sets the live var, persists it,
        and keeps mutual exclusion with Auto-CC.
        """
        value = self.live_ardent_var.get()
        auto = self._live_automation_panel()
        if auto is None:
            print('[!] Automation settings not ready yet — cannot toggle Auto-Ardent')
            self.live_ardent_var.set(not value)
            return

        auto.auto_ardent.set(value)
        auto.auto_change_settings.set('Auto-Ardent', value)
        if value:
            auto.cc_checkbox.deselect()
        auto.auto_change_settings.save_config()
