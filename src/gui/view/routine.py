"""
Routine List Component.

Displays a scrollable list of all components in the current routine.
Selection changes trigger updates to the Details panel.
"""

import tkinter as tk
from src.gui.interfaces import LabelFrame
from src.common import config
from src.gui.theme import Theme


class Routine(LabelFrame):
    """
    Panel displaying the list of routine components.
    
    Shows all components (Points, Commands, etc.) in the current routine
    as a scrollable list. Selecting an item updates the Details panel.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    
    Attributes:
        listbox (tk.Listbox): The scrollable list of components
        scroll (tk.Scrollbar): Vertical scrollbar
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Routine', **kwargs)

        # Create scrollbar
        self.scroll = tk.Scrollbar(self)
        Theme.apply_to_scrollbar(self.scroll)
        self.scroll.pack(side=tk.RIGHT, fill='both', pady=Theme.PADDING['small'])

        # Create listbox with scaled width
        listbox_width = Theme.DIMENSIONS.get('listbox_width', 25)
        self.listbox = tk.Listbox(
            self, 
            width=listbox_width,
            listvariable=config.gui.routine_var,
            exportselection=False,
            activestyle='none',
            yscrollcommand=self.scroll.set
        )
        Theme.apply_to_listbox(self.listbox)
        
        # Disable arrow key navigation (handled elsewhere)
        self.listbox.bind('<Up>', lambda e: 'break')
        self.listbox.bind('<Down>', lambda e: 'break')
        self.listbox.bind('<Left>', lambda e: 'break')
        self.listbox.bind('<Right>', lambda e: 'break')
        
        # Bind selection change to update details
        self.listbox.bind('<<ListboxSelect>>', parent.details.show_details)
        
        self.listbox.pack(
            side=tk.LEFT, 
            expand=True, 
            fill='both', 
            padx=(Theme.PADDING['small'], 0), 
            pady=Theme.PADDING['small']
        )

        # Connect scrollbar to listbox
        self.scroll.config(command=self.listbox.yview)

    def select(self, i):
        """
        Programmatically select an item in the listbox.
        
        Args:
            i: Index of the item to select
        """
        self.listbox.selection_clear(0, 'end')
        self.listbox.selection_set(i)
        self.listbox.see(i)
