"""
Edit Controls Component.

Provides control buttons for manipulating routine components:
- Move up/down: Reorder components or commands
- Delete: Remove selected item
- New: Create a new component
"""

import tkinter as tk
from src.common import config
from src.gui.interfaces import Frame
from src.gui.theme import Theme


class Controls(Frame):
    """
    Control buttons for routine editing.
    
    Provides buttons to move, delete, and create routine components
    and commands. Actions apply to the currently selected item.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to Frame
    
    Attributes:
        up_arrow (tk.Button): Move selected item up
        down_arrow (tk.Button): Move selected item down  
        delete (tk.Button): Delete selected item
        new (tk.Button): Create new component
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)

        # Move up button
        self.up_arrow = tk.Button(self, text='▲', width=6, command=self.move('up'))
        Theme.apply_to_button(self.up_arrow, secondary=True)
        self.up_arrow.grid(row=0, column=0)

        # Move down button
        self.down_arrow = tk.Button(self, text='▼', width=6, command=self.move('down'))
        Theme.apply_to_button(self.down_arrow, secondary=True)
        self.down_arrow.grid(row=0, column=1, padx=(Theme.PADDING['small'], 0))

        # Delete button
        self.delete_btn = tk.Button(self, text='\U00002715', width=3, command=self.delete)
        Theme.apply_to_button(self.delete_btn, secondary=True)
        self.delete_btn.grid(row=0, column=2, padx=(Theme.PADDING['small'], 0))

        # New button
        self.new_btn = tk.Button(self, text='\U00002795', width=6, command=self.new)
        Theme.apply_to_button(self.new_btn)
        self.new_btn.grid(row=0, column=3, padx=(Theme.PADDING['small'], 0))

    def move(self, direction):
        """
        Returns a Button callback that moves the selected item.
        
        Args:
            direction: 'up' or 'down'
            
        Returns:
            Callback function for the button
        """
        assert direction in {'up', 'down'}, f"'{direction}' is an invalid direction."

        def callback():
            components = self.parent.components.listbox.curselection()
            commands = self.parent.commands.listbox.curselection()
            if len(components) > 0:
                p_index = int(components[0])
                if len(commands) > 0:
                    # Move a command within a Point
                    point = config.routine[p_index]
                    c_index = int(commands[0])
                    if direction == 'up':
                        new_index = config.routine.move_command_up(p_index, c_index)
                    else:
                        new_index = config.routine.move_command_down(p_index, c_index)

                    if new_index != c_index:
                        edit = self.parent.parent
                        commands_list = edit.routine.commands
                        commands_list.update_display()
                        commands_list.select(new_index)
                        edit.editor.create_edit_ui(point.commands, new_index,
                                                   commands_list.update_obj)
                else:
                    # Move a component in the routine
                    if direction == 'up':
                        new_index = config.routine.move_component_up(p_index)
                    else:
                        new_index = config.routine.move_component_down(p_index)

                    if new_index != p_index:
                        edit = self.parent.parent
                        components_list = edit.routine.components
                        components_list.select(new_index)
                        edit.editor.create_edit_ui(config.routine.sequence, new_index,
                                                   components_list.update_obj)
        return callback

    def delete(self):
        """Delete the currently selected component or command."""
        components = self.parent.components.listbox.curselection()
        commands = self.parent.commands.listbox.curselection()
        if len(components) > 0:
            p_index = int(components[0])
            if len(commands) > 0:
                # Delete a command from a Point
                c_index = int(commands[0])
                config.routine.delete_command(p_index, c_index)

                edit = self.parent.parent
                edit.routine.commands.update_display()
                edit.routine.commands.clear_selection()
                edit.editor.create_edit_ui(config.routine.sequence, p_index,
                                           edit.routine.components.update_obj)
            else:
                # Delete a component from the routine
                config.routine.delete_component(p_index)

                edit = self.parent.parent
                edit.minimap.redraw()
                edit.routine.components.clear_selection()
                edit.routine.commands_var.set([])
                edit.editor.reset()

    def new(self):
        """Open the UI for creating a new component."""
        self.parent.parent.editor.create_add_prompt()
