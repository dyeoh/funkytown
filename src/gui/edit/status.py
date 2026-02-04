"""
Edit Status Component.

Shows the current command book status in the Edit tab.
Displays the same information as the View tab's Status panel.
"""

import tkinter as tk
from src.common import config
from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme


class Status(LabelFrame):
    """
    Status display for the Edit tab.
    
    Shows the currently loaded command book name, linked to
    the same variable as the View tab's status display.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Status', **kwargs)

        # Configure grid for centered content
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(3, weight=1)

        # Command Book label
        self.cb_label = tk.Label(self, text='Command Book:')
        Theme.apply_to_label(self.cb_label)
        self.cb_label.grid(row=0, column=1, 
                          padx=Theme.PADDING['small'], 
                          pady=Theme.PADDING['small'], 
                          sticky=tk.E)
        
        # Command Book entry (linked to View status)
        self.cb_entry = tk.Entry(
            self, 
            textvariable=config.gui.view.status.curr_cb, 
            state=tk.DISABLED
        )
        Theme.apply_to_entry(self.cb_entry, disabled=True)
        self.cb_entry.grid(row=0, column=2, 
                          padx=(0, Theme.PADDING['small']), 
                          pady=Theme.PADDING['small'], 
                          sticky=tk.EW)
