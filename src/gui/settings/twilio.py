"""
Twilio / Rune Solver Settings Component.

Provides configuration for:
- Twilio SMS alerts (account SID, auth token, from/to numbers, char name)
- Rune solver base URL

Unlike Security/Automation (which persist via the pickle-based Configurable
class), these settings are backed directly by local_settings
(.settings/config.json) - that's what src/modules/twilio.py and
src/modules/rune_solver.py already read from, so this panel edits the
real values in place rather than a disconnected copy.
"""

import tkinter as tk

from src.common.local_settings import local_settings
from src.gui.interfaces import Frame, LabelFrame
from src.gui.theme import Theme


class TwilioSettings(LabelFrame):
    """
    Panel for Twilio SMS alert settings and the rune solver base URL.

    All values are stored in .settings/config.json via local_settings.
    The auth token is masked in the UI like other secrets (password/PIN/OTP).

    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Twilio / Rune Solver', **kwargs)

        notif = local_settings.get_notification_config()

        # ----- Enable SMS Alerts -----
        enabled_row = Frame(self)
        enabled_row.pack(side=tk.TOP, fill='x', expand=True,
                         pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])

        self.sms_enabled_var = tk.BooleanVar(value=bool(notif.get('sms_enabled', False)))
        self.sms_enabled_check = tk.Checkbutton(
            enabled_row,
            text='Enable SMS Alerts',
            variable=self.sms_enabled_var,
            command=self._on_sms_enabled_toggle
        )
        Theme.apply_to_label(self.sms_enabled_check)
        self.sms_enabled_check.pack(side=tk.LEFT)

        # ----- Account SID -----
        self.account_sid_var = tk.StringVar(value=notif.get('twilio_account_sid', '') or '')
        self._add_entry_row('Account SID:', self.account_sid_var)

        # ----- Auth Token (masked) -----
        auth_row = Frame(self)
        auth_row.pack(side=tk.TOP, fill='x', expand=True,
                      pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])

        auth_label = tk.Label(auth_row, text='Auth Token:')
        Theme.apply_to_label(auth_label)
        auth_label.pack(side=tk.LEFT, padx=(0, Theme.PADDING['medium']))

        self.auth_token_var = tk.StringVar(value=notif.get('twilio_auth_token', '') or '')
        self.auth_token_entry = tk.Entry(
            auth_row,
            textvariable=self.auth_token_var,
            show='●',
            width=20,
            state='normal'
        )
        Theme.apply_to_entry(self.auth_token_entry)
        self.auth_token_entry.pack(side=tk.LEFT, fill='x', expand=True)

        self._auth_token_visible = False
        self.auth_token_toggle_btn = tk.Button(
            auth_row,
            text='Show',
            command=self._toggle_auth_token_visibility,
            width=5
        )
        Theme.apply_to_button(self.auth_token_toggle_btn)
        self.auth_token_toggle_btn.pack(side=tk.LEFT, padx=(Theme.PADDING['small'], 0))

        # ----- From Number -----
        self.from_number_var = tk.StringVar(value=notif.get('twilio_from_number', '') or '')
        self._add_entry_row('From Number:', self.from_number_var)

        # ----- To Number -----
        self.to_number_var = tk.StringVar(value=notif.get('twilio_to_number', '') or '')
        self._add_entry_row('To Number:', self.to_number_var)

        # ----- Character Name -----
        self.char_name_var = tk.StringVar(value=notif.get('char_name', '') or '')
        self._add_entry_row('Character Name:', self.char_name_var)

        # ----- Rune Solver Base URL -----
        self.rune_solver_url_var = tk.StringVar(value=local_settings.get_rune_solver_url())
        self._add_entry_row('Rune Solver URL:', self.rune_solver_url_var)

        # ----- Save All Button -----
        save_row = Frame(self)
        save_row.pack(side=tk.TOP, fill='x', expand=True,
                      pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])

        save_btn = tk.Button(
            save_row,
            text='Save All',
            command=self._on_save,
            width=10
        )
        Theme.apply_to_button(save_btn)
        save_btn.pack(side=tk.RIGHT)

    def _add_entry_row(self, label_text: str, var: tk.StringVar) -> tk.Entry:
        """Create a label + entry row, return the entry widget."""
        row = Frame(self)
        row.pack(side=tk.TOP, fill='x', expand=True,
                 pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])

        label = tk.Label(row, text=label_text)
        Theme.apply_to_label(label)
        label.pack(side=tk.LEFT, padx=(0, Theme.PADDING['medium']))

        entry = tk.Entry(row, textvariable=var, width=20, state='normal')
        Theme.apply_to_entry(entry)
        entry.pack(side=tk.LEFT, fill='x', expand=True)
        return entry

    def _on_sms_enabled_toggle(self):
        """Persist the 'SMS enabled' toggle immediately."""
        local_settings.set('notifications.sms_enabled', self.sms_enabled_var.get())
        local_settings.save()

    def _toggle_auth_token_visibility(self):
        """Toggle auth token visibility between masked and plain text."""
        self._auth_token_visible = not self._auth_token_visible
        self.auth_token_entry.config(show='' if self._auth_token_visible else '●')
        self.auth_token_toggle_btn.config(text='Hide' if self._auth_token_visible else 'Show')

    def _on_save(self):
        """Save all Twilio + rune solver settings to local_settings."""
        local_settings.set('notifications.sms_enabled', self.sms_enabled_var.get())
        local_settings.set('notifications.twilio_account_sid', self.account_sid_var.get().strip())
        local_settings.set('notifications.twilio_auth_token', self.auth_token_var.get().strip())
        local_settings.set('notifications.twilio_from_number', self.from_number_var.get().strip())
        local_settings.set('notifications.twilio_to_number', self.to_number_var.get().strip())
        local_settings.set('notifications.char_name', self.char_name_var.get().strip())
        local_settings.set('rune_solver.base_url', self.rune_solver_url_var.get().strip())
        local_settings.save()
        print("[TwilioSettings] Settings saved.")
