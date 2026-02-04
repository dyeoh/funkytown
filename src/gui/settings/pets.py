"""
Pet Settings Component.

Provides configuration options for pet management:
- Auto-feed toggle
- Number of pets to feed (1-3)
- Twin coupons to store (0-4)

Settings are persisted to a configuration file.
"""

import tkinter as tk
from src.gui.interfaces import LabelFrame, Frame
from src.common.interfaces import Configurable
from src.gui.theme import Theme


class Pets(LabelFrame):
    """
    Panel with pet management settings.
    
    Allows configuration of automatic pet feeding behavior including
    whether to auto-feed, how many pets to manage, and twin coupon
    storage.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    
    Attributes:
        auto_feed (tk.BooleanVar): Auto-feed toggle state
        num_pets (tk.IntVar): Number of pets to feed (1-3)
        twin_coupons (tk.IntVar): Twin coupons to store (0-4)
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Pets', **kwargs)

        # Load saved settings
        self.pet_settings = PetSettings('pets')
        self.auto_feed = tk.BooleanVar(value=self.pet_settings.get('Auto-feed'))
        self.num_pets = tk.IntVar(value=self.pet_settings.get('Num pets'))
        self.twin_coupons = tk.IntVar(value=self.pet_settings.get('Twin coupons'))

        # ----- Auto-feed Toggle -----
        feed_row = Frame(self)
        feed_row.pack(side=tk.TOP, fill='x', expand=True, 
                     pady=Theme.PADDING['small'], padx=Theme.PADDING['small'])
        
        check = tk.Checkbutton(
            feed_row,
            variable=self.auto_feed,
            text='Auto-feed',
            command=self._on_change
        )
        Theme.apply_to_checkbutton(check)
        check.pack()

        # ----- Number of Pets -----
        num_row = Frame(self)
        num_row.pack(side=tk.TOP, fill='x', expand=True, 
                    pady=(0, Theme.PADDING['small']), padx=Theme.PADDING['small'])
        
        label = tk.Label(num_row, text='Number of pets to feed:')
        Theme.apply_to_label(label)
        label.pack(side=tk.LEFT, padx=(0, Theme.PADDING['large']))
        
        radio_group = Frame(num_row)
        radio_group.pack(side=tk.LEFT)
        
        for i in range(1, 4):
            radio = tk.Radiobutton(
                radio_group,
                text=str(i),
                variable=self.num_pets,
                value=i,
                command=self._on_change
            )
            Theme.apply_to_radiobutton(radio)
            radio.pack(side=tk.LEFT, padx=(0, Theme.PADDING['medium']))

        # ----- Twin Coupons -----
        coupon_row = Frame(self)
        coupon_row.pack(side=tk.TOP, fill='x', expand=True, 
                       pady=(0, Theme.PADDING['small']), padx=Theme.PADDING['small'])
        
        coupon_label = tk.Label(coupon_row, text='Twin coupons to store:')
        Theme.apply_to_label(coupon_label)
        coupon_label.pack(side=tk.LEFT, padx=(0, Theme.PADDING['large']))
        
        coupon_radio_group = Frame(coupon_row)
        coupon_radio_group.pack(side=tk.LEFT)
        
        for i in range(0, 5):
            radio = tk.Radiobutton(
                coupon_radio_group,
                text=str(i),
                variable=self.twin_coupons,
                value=i,
                command=self._on_change
            )
            Theme.apply_to_radiobutton(radio)
            radio.pack(side=tk.LEFT, padx=(0, Theme.PADDING['medium']))

    def _on_change(self):
        """Save all pet settings when any value changes."""
        self.pet_settings.set('Auto-feed', self.auto_feed.get())
        self.pet_settings.set('Num pets', self.num_pets.get())
        self.pet_settings.set('Twin coupons', self.twin_coupons.get())
        self.pet_settings.save_config()


class PetSettings(Configurable):
    """
    Persistent configuration for pet settings.
    
    Stores pet management preferences to a file and loads them on startup.
    
    Attributes:
        DEFAULT_CONFIG: Default values for all settings
    """
    
    DEFAULT_CONFIG = {
        'Auto-feed': False,
        'Num pets': 1,
        'Twin coupons': 4
    }

    def get(self, key):
        """Get a setting value by key."""
        return self.config[key]

    def set(self, key, value):
        """Set a setting value."""
        assert key in self.config
        self.config[key] = value
