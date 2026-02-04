"""
View Tab - Main Monitoring Dashboard.

This tab displays the current state of the bot including:
- Real-time minimap with player position and path visualization
- Current routine components being executed
- Bot status and loaded command book information
- Detailed information about selected routine components

The layout adjusts to window size with proper content arrangement.
"""

import tkinter as tk
from src.gui.view.details import Details
from src.gui.view.minimap import Minimap
from src.gui.view.routine import Routine
from src.gui.view.status import Status
from src.gui.interfaces import Tab, Frame
from src.gui.theme import Theme


class View(Tab):
    """
    The main monitoring tab showing bot status and minimap.
    
    Layout:
        - Left column: Routine list
        - Right column: Minimap, Status, and Details panels (stacked)
    
    Args:
        parent: Parent ttk.Notebook widget
        **kwargs: Additional arguments passed to Tab
    
    Attributes:
        minimap (Minimap): Real-time minimap display
        status (Status): Current bot status and preset buttons
        details (Details): Selected component information
        routine (Routine): List of routine components
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'View', **kwargs)

        # Configure grid for centered two-column layout
        self.grid_columnconfigure(0, weight=1)  # Left spacer
        self.grid_columnconfigure(1, weight=0)  # Routine column (fixed)
        self.grid_columnconfigure(2, weight=0)  # Info column (fixed)
        self.grid_columnconfigure(3, weight=1)  # Right spacer

        # ----- Right Column Container -----
        right_column = Frame(self)
        right_column.grid(row=0, column=2, sticky='n', 
                         padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])

        # Minimap panel - shows real-time game minimap with overlays
        self.minimap = Minimap(right_column)
        self.minimap.pack(fill='x', pady=(0, Theme.PADDING['medium']))

        # Status panel - shows current command book, routine, and bot state
        self.status = Status(right_column)
        self.status.pack(fill='x', pady=(0, Theme.PADDING['medium']))

        # Details panel - shows info about selected routine component
        # Must be created before Routine (which binds to it)
        self.details = Details(right_column)
        self.details.pack(fill='x')

        # ----- Left Column: Routine List -----
        # Created last because it binds to self.details
        self.routine = Routine(self)
        self.routine.grid(row=0, column=1, sticky='ns', 
                         padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])
        self.routine = Routine(self)
        self.routine.grid(row=0, column=1, sticky='nsew', 
                         padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])
