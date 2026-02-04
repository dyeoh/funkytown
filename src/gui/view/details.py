"""
Details Display Component.

Shows detailed information about the currently selected routine component,
including all its configuration variables and values. The display updates
automatically when the selection changes in the routine list.
"""

import tkinter as tk
from src.gui.interfaces import LabelFrame
from src.common import config
from src.gui.theme import Theme


class Details(LabelFrame):
    """
    Panel displaying detailed information about a selected routine component.
    
    Shows the component name and all its configured variables in a
    scrollable text area. Updates automatically when selection changes.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    
    Attributes:
        name_var (tk.StringVar): The component name to display
        text (tk.Text): Scrollable text area for variable details
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Details', **kwargs)
        
        # Component name display
        self.name_var = tk.StringVar()
        self.name = tk.Entry(
            self, 
            textvariable=self.name_var, 
            justify=tk.CENTER, 
            state=tk.DISABLED
        )
        Theme.apply_to_entry(self.name, disabled=True)
        self.name.pack(pady=(Theme.PADDING['small'], Theme.PADDING['tiny']))

        # Scrollbar for text area
        self.scroll = tk.Scrollbar(self)
        Theme.apply_to_scrollbar(self.scroll)
        self.scroll.pack(side=tk.RIGHT, fill=tk.Y, pady=Theme.PADDING['small'])

        # Text area for variable details
        self.text = tk.Text(
            self, 
            width=1, 
            height=10,
            yscrollcommand=self.scroll.set,
            state=tk.DISABLED, 
            wrap=tk.WORD
        )
        Theme.apply_to_text(self.text)
        self.text.pack(
            side=tk.LEFT, 
            expand=True, 
            fill='both', 
            padx=(Theme.PADDING['small'], 0), 
            pady=(0, Theme.PADDING['small'])
        )

        # Connect scrollbar to text widget
        self.scroll.config(command=self.text.yview)

    def show_details(self, e):
        """
        Callback for updating details when Listbox selection changes.
        
        Args:
            e: The Tkinter event containing the widget reference
        """
        selections = e.widget.curselection()
        if len(selections) > 0:
            index = int(selections[0])
            self.display_info(index)

    def update_details(self):
        """Update details to show info about the current selection."""
        # Access routine through config.gui.view since our parent is a Frame, not View
        if hasattr(config, 'gui') and config.gui and hasattr(config.gui, 'view'):
            selects = config.gui.view.routine.listbox.curselection()
            if len(selects) > 0:
                self.display_info(int(selects[0]))
            else:
                self.clear_info()

    def display_info(self, index):
        """
        Display information about the component at the given index.
        
        Args:
            index: The index of the component in the routine sequence
        """
        self.text.config(state=tk.NORMAL)

        info = config.routine[index].info()
        self.name_var.set(info['name'])
        
        # Format variables as "key: value" lines
        arr = []
        for key, value in info['vars'].items():
            arr.append(f'{key}: {value}')
        
        self.text.delete(1.0, 'end')
        self.text.insert(1.0, '\n'.join(arr))

        self.text.config(state=tk.DISABLED)

    def clear_info(self):
        """Clear all displayed information."""
        self.name_var.set('')
        self.text.config(state=tk.NORMAL)
        self.text.delete(1.0, 'end')
        self.text.config(state=tk.DISABLED)
