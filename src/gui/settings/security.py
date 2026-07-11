"""
Security Settings Component.

Provides configuration for security-related settings:
- Login credentials (username + password) for game login
- 2nd Password (PIN) for character swap and storage access
- OTP Secret for TOTP-based two-factor authentication

Settings are persisted to a configuration file.
"""

import tkinter as tk

from src.common import config
from src.common.interfaces import Configurable
from src.gui.interfaces import Frame, LabelFrame
from src.gui.theme import Theme


class Security(LabelFrame):
    """
    Panel with security settings (login credentials + PIN + OTP secret).

    Allows configuration of:
    - Login username and password for game client authentication
    - 2nd password (PIN) for character swap and storage access
    - OTP secret for TOTP two-factor authentication (compatible with
      Microsoft Authenticator, Google Authenticator, Authy, etc.)

    All values are stored locally and masked in the UI.

    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Security', **kwargs)

        # Load saved settings
        self._settings = SecuritySettings('security')

        # ----- Login Username -----
        user_row = Frame(self)
        user_row.pack(side=tk.TOP, fill='x', expand=True,
                      pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])

        user_label = tk.Label(user_row, text='Username:')
        Theme.apply_to_label(user_label)
        user_label.pack(side=tk.LEFT, padx=(0, Theme.PADDING['medium']))

        self.username_var = tk.StringVar(value=self._settings.get('login_username') or '')
        self.username_entry = tk.Entry(
            user_row,
            textvariable=self.username_var,
            width=20,
            state='normal'
        )
        Theme.apply_to_entry(self.username_entry)
        self.username_entry.pack(side=tk.LEFT, fill='x', expand=True)

        # ----- Username Saved in Game -----
        saved_row = Frame(self)
        saved_row.pack(side=tk.TOP, fill='x', expand=True,
                       pady=(0, Theme.PADDING['small']), padx=Theme.PADDING['small'])

        self.username_saved_var = tk.BooleanVar(
            value=bool(self._settings.get('login_username_saved')))
        self.username_saved_check = tk.Checkbutton(
            saved_row,
            text='Username saved in game (skip typing it)',
            variable=self.username_saved_var,
            command=self._on_username_saved_toggle
        )
        Theme.apply_to_label(self.username_saved_check)
        self.username_saved_check.pack(side=tk.LEFT)

        # ----- Enable Auto Login -----
        autologin_row = Frame(self)
        autologin_row.pack(side=tk.TOP, fill='x', expand=True,
                           pady=(0, Theme.PADDING['small']), padx=Theme.PADDING['small'])

        self.enable_auto_login_var = tk.BooleanVar(
            value=bool(self._settings.get('enable_auto_login')))
        self.enable_auto_login_check = tk.Checkbutton(
            autologin_row,
            text='Enable Auto Login',
            variable=self.enable_auto_login_var,
            command=self._on_enable_auto_login_toggle
        )
        Theme.apply_to_label(self.enable_auto_login_check)
        self.enable_auto_login_check.pack(side=tk.LEFT)

        # ----- Login Password -----
        pass_row = Frame(self)
        pass_row.pack(side=tk.TOP, fill='x', expand=True,
                      pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])

        pass_label = tk.Label(pass_row, text='Password:')
        Theme.apply_to_label(pass_label)
        pass_label.pack(side=tk.LEFT, padx=(0, Theme.PADDING['medium']))

        self.password_var = tk.StringVar(value=self._settings.get('login_password') or '')
        self.password_entry = tk.Entry(
            pass_row,
            textvariable=self.password_var,
            show='●',
            width=20,
            state='normal'
        )
        Theme.apply_to_entry(self.password_entry)
        self.password_entry.pack(side=tk.LEFT, fill='x', expand=True)

        # Toggle password visibility
        self._pass_visible = False
        self.pass_toggle_btn = tk.Button(
            pass_row,
            text='Show',
            command=self._toggle_password_visibility,
            width=5
        )
        Theme.apply_to_button(self.pass_toggle_btn)
        self.pass_toggle_btn.pack(side=tk.LEFT, padx=(Theme.PADDING['small'], 0))

        # ----- PIN Entry -----
        pin_row = Frame(self)
        pin_row.pack(side=tk.TOP, fill='x', expand=True,
                     pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])

        label = tk.Label(pin_row, text='2nd Password:')
        Theme.apply_to_label(label)
        label.pack(side=tk.LEFT, padx=(0, Theme.PADDING['medium']))

        self.pin_var = tk.StringVar(value=self._settings.get('pin') or '')
        self.pin_entry = tk.Entry(
            pin_row,
            textvariable=self.pin_var,
            show='●',
            width=20,
            state='normal'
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

        # ----- OTP Secret -----
        otp_row = Frame(self)
        otp_row.pack(side=tk.TOP, fill='x', expand=True,
                     pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])

        otp_label = tk.Label(otp_row, text='OTP Secret:')
        Theme.apply_to_label(otp_label)
        otp_label.pack(side=tk.LEFT, padx=(0, Theme.PADDING['medium']))

        self.otp_var = tk.StringVar(value=self._settings.get('otp_secret') or '')
        self.otp_entry = tk.Entry(
            otp_row,
            textvariable=self.otp_var,
            show='●',
            width=20,
            state='normal'
        )
        Theme.apply_to_entry(self.otp_entry)
        self.otp_entry.pack(side=tk.LEFT, fill='x', expand=True)

        # Toggle OTP visibility
        self._otp_visible = False
        self.otp_toggle_btn = tk.Button(
            otp_row,
            text='Show',
            command=self._toggle_otp_visibility,
            width=5
        )
        Theme.apply_to_button(self.otp_toggle_btn)
        self.otp_toggle_btn.pack(side=tk.LEFT, padx=(Theme.PADDING['small'], 0))

        # Clear OTP button
        self.otp_clear_btn = tk.Button(
            otp_row,
            text='Clear',
            command=self._clear_otp,
            width=5
        )
        Theme.apply_to_button(self.otp_clear_btn)
        self.otp_clear_btn.pack(side=tk.LEFT, padx=(Theme.PADDING['small'], 0))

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

        # Publish to config for runtime access
        config.login_username = self.username_var.get()
        config.login_password = self.password_var.get()
        config.login_username_saved = self.username_saved_var.get()
        config.enable_auto_login = self.enable_auto_login_var.get()
        config.pin = self.pin_var.get()
        config.otp_secret = self.otp_var.get()

    def _on_username_saved_toggle(self):
        """Persist the 'username saved in game' toggle and update config."""
        val = self.username_saved_var.get()
        self._settings.set('login_username_saved', val)
        self._settings.save_config()
        config.login_username_saved = val

    def _on_enable_auto_login_toggle(self):
        """Persist the 'enable auto login' toggle and update config."""
        val = self.enable_auto_login_var.get()
        self._settings.set('enable_auto_login', val)
        self._settings.save_config()
        config.enable_auto_login = val

    def _toggle_password_visibility(self):
        """Toggle login password visibility between masked and plain text."""
        self._pass_visible = not self._pass_visible
        self.password_entry.config(show='' if self._pass_visible else '●')
        self.pass_toggle_btn.config(text='Hide' if self._pass_visible else 'Show')

    def _toggle_visibility(self):
        """Toggle PIN visibility between masked and plain text."""
        self._visible = not self._visible
        self.pin_entry.config(show='' if self._visible else '●')
        self.toggle_btn.config(text='Hide' if self._visible else 'Show')

    def _toggle_otp_visibility(self):
        """Toggle OTP secret visibility between masked and plain text."""
        self._otp_visible = not self._otp_visible
        self.otp_entry.config(show='' if self._otp_visible else '●')
        self.otp_toggle_btn.config(text='Hide' if self._otp_visible else 'Show')

    def _clear_otp(self):
        """Clear the OTP secret field and save."""
        self.otp_var.set('')
        self._settings.set('otp_secret', '')
        self._settings.save_config()
        config.otp_secret = ''
        print("[Security] OTP secret cleared.")

    def _on_save(self):
        """Save all security settings to persistent config and update global config."""
        username = self.username_var.get()
        password = self.password_var.get()
        pin = self.pin_var.get()
        otp_secret = self.otp_var.get().strip()

        self._settings.set('login_username', username)
        self._settings.set('login_password', password)
        self._settings.set('login_username_saved', self.username_saved_var.get())
        self._settings.set('enable_auto_login', self.enable_auto_login_var.get())
        self._settings.set('pin', pin)
        self._settings.set('otp_secret', otp_secret)
        self._settings.save_config()

        config.login_username = username
        config.login_password = password
        config.login_username_saved = self.username_saved_var.get()
        config.enable_auto_login = self.enable_auto_login_var.get()
        config.pin = pin
        config.otp_secret = otp_secret
        print("[Security] Settings saved.")


def preload_security_config():
    """Load persisted security settings into config synchronously.

    server_monitor starts polling (and can drive the state machine to
    BotState.LOGIN) before GUI()/Security.__init__ ever runs, since GUI
    construction happens after server_monitor.start() in main.py. Without
    this, config.enable_auto_login (and friends) would still be at their
    hardcoded module defaults the first time a LOGIN state fires, so
    auto-login could silently miss the client's very first login screen.
    """
    settings = SecuritySettings('security')
    config.login_username = settings.get('login_username')
    config.login_password = settings.get('login_password')
    config.login_username_saved = bool(settings.get('login_username_saved'))
    config.enable_auto_login = bool(settings.get('enable_auto_login'))
    config.pin = settings.get('pin')
    config.otp_secret = settings.get('otp_secret')


class SecuritySettings(Configurable):
    """
    Persistent configuration for security settings.

    Stores the 2nd password PIN to a file and loads on startup.
    Falls back to 2ND_PASSWORD env var if no saved config exists.
    """

    DEFAULT_CONFIG = {
        'login_username': '',
        'login_password': '',
        'login_username_saved': False,
        'enable_auto_login': False,
        'pin': '',
        'otp_secret': '',
    }

    def get(self, key):
        """Get a setting value by key."""
        return self.config[key]

    def set(self, key, value):
        """Set a setting value."""
        assert key in self.config
        self.config[key] = value
