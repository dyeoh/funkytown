"""
Recorded Positions Component.

Displays a list of recently recorded player positions that can be
used to create new Points. Positions are recorded automatically
when the record hotkey is pressed.
"""

import tkinter as tk
from src.routine.components import Point
from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme


class Record(LabelFrame):
    """
    Panel showing recorded player positions.
    
    Maintains a list of recently recorded positions that can be
    selected to create new Points. Oldest entries are removed
    when the maximum size is reached.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    
    Attributes:
        MAX_SIZE (int): Maximum number of entries to keep
        entries (list): List of (timestamp, location) tuples
        listbox (tk.Listbox): Display listbox
    """
    
    MAX_SIZE = 20

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Recorded Positions', **kwargs)

        self.entries = []
        self.display_var = tk.StringVar()

        # Scrollbar
        self.scroll = tk.Scrollbar(self)
        Theme.apply_to_scrollbar(self.scroll)
        self.scroll.pack(side=tk.RIGHT, fill='y', pady=Theme.PADDING['small'])

        # Listbox showing recorded positions
        listbox_width = Theme.DIMENSIONS.get('listbox_width', 25)
        self.listbox = tk.Listbox(
            self, 
            width=listbox_width,
            listvariable=self.display_var,
            exportselection=False,
            activestyle='none',
            yscrollcommand=self.scroll.set
        )
        Theme.apply_to_listbox(self.listbox)
        
        # Disable arrow key navigation
        self.listbox.bind('<Up>', lambda e: 'break')
        self.listbox.bind('<Down>', lambda e: 'break')
        self.listbox.bind('<Left>', lambda e: 'break')
        self.listbox.bind('<Right>', lambda e: 'break')
        self.listbox.bind('<<ListboxSelect>>', self.on_select)
        
        self.listbox.pack(
            side=tk.LEFT, 
            expand=True, 
            fill='both', 
            padx=(Theme.PADDING['small'], 0), 
            pady=Theme.PADDING['small']
        )

        self.scroll.config(command=self.listbox.yview)

    def add_entry(self, time, location):
        """
        Adds a new recorded location to the Listbox. Pops the oldest entry if
        Record.MAX_SIZE has been reached.
        """

        if len(self.entries) > Record.MAX_SIZE:
            self.entries.pop()
        self.entries.insert(0, (time, location))
        self.display_var.set(tuple(f'{x[0]}  -  ({x[1][0]}, {x[1][1]})' for x in self.entries))
        self.listbox.see(0)

    def on_select(self, e):
        selects = e.widget.curselection()
        if len(selects) > 0:
            index = int(selects[0])
            pos = self.entries[index][1]
            self.parent.minimap.draw_point(tuple(float(x) for x in pos))

            routine = self.parent.routine
            routine.components.clear_selection()
            routine.commands.clear_selection()
            routine.commands.clear_contents()

            kwargs = {'x': pos[0], 'y': pos[1]}
            self.parent.editor.create_add_ui(Point, kwargs=kwargs)

    def clear_selection(self):
        self.listbox.selection_clear(0, 'end')
