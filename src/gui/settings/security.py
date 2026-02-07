"""
Security Settings Component.

Provides configuration for security-related settings:
- 2nd Password (PIN) for character swap and storage access

Settings are persisted to a configuration file.
"""

import os
import tkinter as tk
from src.gui.interfaces import LabelFrame, Frame
from src.common.interfaces import Configurable
from src.common import config
from src.gui.theme import Theme


class Security(LabelFrame):
    """
    Panel with security settings (2nd password / PIN entry).

    Allows configuration of the 2nd password used for character swap
    and storage access. The PIN is stored locally and masked in the UI.

    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Security', **kwargs)

        # Load saved settings
        self._settings = SecuritySettings('security')

        # ----- PIN Entry -----
        pin_row = Frame(self)
        pin_row.pack(side=tk.TOP, fill='x', expand=True,
                     pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])

        label = tk.Label(pin_row, text='2nd Password:')
        Theme.apply_to_label(label)
        label.pack(side=tk.LEFT, padx=(0, Theme.PADDING['medium']))

        self.pin_var = tk.StringVar(value=self._settings.get('pin'))
        self.pin_entry = tk.Entry(
            pin_row,
            textvariable=self.pin_var,
            show='●',
            width=20
        )
        Theme.apply_to_entry(self.pin_entry)
        self.pin_entry.pack(side=tk.LEFT, fill='x', expand=True)

        # Toggle visibility button
        self._visible = False
        self.toggle_btn = tk.Button(
            pin_row,
            text='Show',
            command=self._toggle_visibility,
            width=5
        )
        Theme.apply_to_button(self.toggle_btn)
        self.toggle_btn.pack(side=tk.LEFT, padx=(Theme.PADDING['small'], 0))

        # Save button
        save_btn = tk.Button(
            pin_row,
            text='Save',
            command=self._on_save,
            width=5
        )
        Theme.apply_to_button(save_btn)
        save_btn.pack(side=tk.LEFT, padx=(Theme.PADDING['small'], 0))

        # Publish to config for GamePin to read
        config.pin = self.pin_var.get()

    def _toggle_visibility(self):
        """Toggle PIN visibility between masked and plain text."""
        self._visible = not self._visible
        self.pin_entry.config(show='' if self._visible else '●')
        self.toggle_btn.config(text='Hide' if self._visible else 'Show')

    def _on_save(self):
        """Save the PIN to persistent config and update global config."""
        pin = self.pin_var.get()
        self._settings.set('pin', pin)
        self._settings.save_config()
        config.pin = pin
        print("[Security] PIN saved.")


class SecuritySettings(Configurable):
    """
    Persistent configuration for security settings.

    Stores the 2nd password PIN to a file and loads on startup.
    Falls back to 2ND_PASSWORD env var if no saved config exists.
    """

    DEFAULT_CONFIG = {
        'pin': os.getenv('2ND_PASSWORD', '')
    }

    def get(self, key):
        """Get a setting value by key."""
        return self.config[key]

    def set(self, key, value):
        """Set a setting value."""
        assert key in self.config
        self.config[key] = value
