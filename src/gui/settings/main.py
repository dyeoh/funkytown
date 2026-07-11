"""
Settings Tab - Configuration Panel.

This tab provides configuration options including:
- Auto Maple control keybindings
- In-game keybindings
- Ardent keybindings
- Pet management settings
- Automation toggles
- Device settings (Interception keyboard/mouse IDs)
- Class-specific command book keybindings

The layout uses a two-column design with a scrollable left panel to handle
content overflow on smaller screens.
"""

import tkinter as tk

from src.common import config
from src.gui.interfaces import Frame, KeyBindings, ScrollableFrame, Tab
from src.gui.settings.automation import Automation
from src.gui.settings.devices import DeviceSettings
from src.gui.settings.pets import Pets
from src.gui.settings.presets import Presets
from src.gui.settings.security import Security
from src.gui.settings.twilio import TwilioSettings
from src.gui.theme import Theme


class Settings(Tab):
    """
    Settings tab for configuring the bot.

    Layout:
        - Left column (scrollable): Control bindings, game bindings,
          Ardent bindings, pet settings, automation toggles
        - Right column: Class-specific command book bindings

    Args:
        parent: Parent ttk.Notebook widget
        **kwargs: Additional arguments passed to Tab

    Attributes:
        controls (KeyBindings): Auto Maple hotkey configuration
        common_bindings (KeyBindings): In-game keybinding configuration
        ardent_bindings (KeyBindings): Ardent-specific keybindings
        pets (Pets): Pet management settings
        auto (Automation): Automation toggle settings
        class_bindings (KeyBindings): Current command book keybindings
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Settings', **kwargs)

        # Configure grid for two-column layout
        self.columnconfigure(0, weight=1)  # Left spacer
        self.columnconfigure(1, weight=0)  # Left column
        self.columnconfigure(2, weight=0)  # Right column
        self.columnconfigure(3, weight=1)  # Right spacer
        self.rowconfigure(0, weight=1)     # Allow vertical expansion

        # ----- Left Column (Scrollable) -----
        self.left_scroll = ScrollableFrame(self)
        self.left_scroll.grid(row=0, column=1, sticky='nsew',
                              padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])

        # Use the interior frame for content
        self.column1 = self.left_scroll.interior

        # Auto Maple control keybindings (e.g., start/stop)
        self.controls = KeyBindings(self.column1, 'Auto Maple Controls', config.listener)
        self.controls.pack(side=tk.TOP, fill='x', expand=True)

        # In-game keybindings (common actions like jump, interact)
        self.common_bindings = KeyBindings(self.column1, 'In-game Keybindings', config.bot)
        self.common_bindings.pack(side=tk.TOP, fill='x', expand=True,
                                  pady=(Theme.PADDING['medium'], 0))

        # Ardent-specific keybindings
        self.ardent_bindings = KeyBindings(self.column1, 'Ardent Keybindings', config.ardent)
        self.ardent_bindings.pack(side=tk.TOP, fill='x', expand=True,
                                  pady=(Theme.PADDING['medium'], 0))

        # Pet management settings
        self.pets = Pets(self.column1)
        self.pets.pack(side=tk.TOP, fill='x', expand=True,
                      pady=(Theme.PADDING['medium'], 0))

        # Security settings (2nd password / PIN)
        self.security = Security(self.column1)
        self.security.pack(side=tk.TOP, fill='x', expand=True,
                          pady=(Theme.PADDING['medium'], 0))

        # Twilio SMS alerts + rune solver base URL
        self.twilio = TwilioSettings(self.column1)
        self.twilio.pack(side=tk.TOP, fill='x', expand=True,
                        pady=(Theme.PADDING['medium'], 0))

        # Automation toggles
        self.auto = Automation(self.column1)
        self.auto.pack(side=tk.TOP, fill='x', expand=True,
                      pady=(Theme.PADDING['medium'], 0))

        # Device settings (Interception keyboard/mouse IDs)
        self.devices = DeviceSettings(self.column1)
        self.devices.pack(side=tk.TOP, fill='x', expand=True,
                         pady=(Theme.PADDING['medium'], 0))

        # Preset management (command book + routine per slot)
        self.presets = Presets(self.column1)
        self.presets.pack(side=tk.TOP, fill='x', expand=True,
                         pady=(Theme.PADDING['medium'], 0))

        # ----- Right Column -----
        self.column2 = Frame(self)
        self.column2.grid(row=0, column=2, sticky=tk.N,
                         padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])

        # Class-specific command book keybindings
        self.class_bindings = KeyBindings(self.column2, 'No Command Book Selected', None)
        self.class_bindings.pack(side=tk.TOP, fill='x', expand=True)

    def update_class_bindings(self):
        """
        Update the class bindings panel for a newly loaded command book.

        Destroys the current panel and creates a new one with the
        current command book's keybindings.
        """
        self.class_bindings.destroy()
        class_name = config.bot.command_book.name.capitalize()
        self.class_bindings = KeyBindings(
            self.column2,
            f'{class_name} Keybindings',
            config.bot.command_book
        )
        self.class_bindings.pack(side=tk.TOP, fill='x', expand=True)
