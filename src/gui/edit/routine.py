"""
Edit Routine Component.

Container for the routine editing interface, including:
- Components list (Points, Labels, etc.)
- Commands list (actions within Points)
- Control buttons (move, delete, add)
"""

import tkinter as tk
from src.gui.edit.commands import Commands
from src.gui.edit.components import Components
from src.gui.edit.controls import Controls
from src.gui.interfaces import LabelFrame, Frame
from src.gui.theme import Theme


class Routine(LabelFrame):
    """
    Container panel for routine component and command lists.
    
    Provides a two-column layout with Components on the left,
    Commands on the right, and control buttons at the bottom.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    
    Attributes:
        components (Components): List of routine components
        commands (Commands): List of commands for selected Point
        commands_var (tk.StringVar): Variable for commands listbox
        controls (Controls): Movement and editing buttons
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Routine', **kwargs)

        # Configure grid for expansion
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        # Container for the two lists
        self.list_frame = Frame(self)
        self.list_frame.grid(row=0, column=0, sticky=tk.NSEW)
        self.list_frame.rowconfigure(0, weight=1)

        # Components list (Points, Labels, etc.)
        self.components = Components(self.list_frame)
        self.components.grid(row=0, column=0, sticky=tk.NSEW)

        # Commands variable for the commands listbox
        self.commands_var = tk.StringVar()

        # Commands list (actions within selected Point)
        self.commands = Commands(self.list_frame)
        self.commands.grid(row=0, column=1, sticky=tk.NSEW)

        # Control buttons (move, delete, add)
        self.controls = Controls(self)
        self.controls.grid(row=1, column=0)
