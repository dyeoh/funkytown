"""
File Menu.

Provides file operations:
- New Routine: Create an empty routine
- Save Routine: Save current routine to file
- Load Command Book: Load a command book Python file
- Load Routine: Load a routine CSV file

Most options require a command book to be loaded first.
"""

import os
import tkinter as tk
from src.common import config, utils
from src.gui.theme import Theme
from tkinter.filedialog import askopenfilename, asksaveasfilename
from tkinter.messagebox import askyesno


class File:
    """
    File menu for routine and command book management.
    
    Provides commands for loading and saving routines and command
    books. Routine operations are disabled until a command book is loaded.
    
    Args:
        parent: Parent dropdown menu (tk.Menu)
        **kwargs: Additional arguments (unused)
    """
    
    def __init__(self, parent, **kwargs):
        self._menu = parent
        
        # Apply theme styling to the menu
        Theme.apply_to_menu(parent)
        
        # New Routine - creates empty routine (requires command book)
        parent.add_command(
            label='New Routine',
            command=utils.async_callback(parent, File._new_routine),
            state=tk.DISABLED
        )
        
        # Save Routine - save current routine to CSV (requires command book)
        parent.add_command(
            label='Save Routine',
            command=utils.async_callback(parent, File._save_routine),
            state=tk.DISABLED
        )
        
        parent.add_separator()
        
        # Load Command Book - always available
        parent.add_command(
            label='Load Command Book', 
            command=utils.async_callback(parent, File._load_commands)
        )
        
        # Load Routine - load routine CSV (requires command book)
        parent.add_command(
            label='Load Routine',
            command=utils.async_callback(parent, File._load_routine),
            state=tk.DISABLED
        )

    def enable_routine_state(self):
        """Enable routine-related menu items after command book is loaded."""
        self._menu.entryconfig('New Routine', state=tk.NORMAL)
        self._menu.entryconfig('Save Routine', state=tk.NORMAL)
        self._menu.entryconfig('Load Routine', state=tk.NORMAL)

    @staticmethod
    @utils.run_if_disabled('\n[!] Cannot create a new routine while Auto Maple is enabled')
    def _new_routine():
        if config.routine.dirty:
            if not askyesno(title='New Routine',
                            message='The current routine has unsaved changes. '
                                    'Would you like to proceed anyways?',
                            icon='warning'):
                return
        config.routine.clear()

    @staticmethod
    @utils.run_if_disabled('\n[!] Cannot save routines while Auto Maple is enabled')
    def _save_routine():
        file_path = asksaveasfilename(initialdir=get_routines_dir(),
                                      title='Save routine',
                                      filetypes=[('*.csv', '*.csv')],
                                      defaultextension='*.csv')
        if file_path:
            config.routine.save(file_path)

    @staticmethod
    @utils.run_if_disabled('\n[!] Cannot load routines while Auto Maple is enabled')
    def _load_routine():
        if config.routine.dirty:
            if not askyesno(title='Load Routine',
                            message='The current routine has unsaved changes. '
                                    'Would you like to proceed anyways?',
                            icon='warning'):
                return
        file_path = askopenfilename(initialdir=get_routines_dir(),
                                    title='Select a routine',
                                    filetypes=[('*.csv', '*.csv')])
        if file_path:
            config.routine.load(file_path)

    @staticmethod
    @utils.run_if_disabled('\n[!] Cannot load command books while Auto Maple is enabled')
    def _load_commands():
        if config.routine.dirty:
            if not askyesno(title='Load Command Book',
                            message='Loading a new command book will discard the current routine, '
                                    'which has unsaved changes. Would you like to proceed anyways?',
                            icon='warning'):
                return
        file_path = askopenfilename(initialdir=os.path.join(config.RESOURCES_DIR, 'command_books'),
                                    title='Select a command book',
                                    filetypes=[('*.py', '*.py')])
        if file_path:
            config.bot.load_commands(file_path)


def get_routines_dir():
    target = os.path.join(config.RESOURCES_DIR, 'routines', config.bot.command_book.name)
    if not os.path.exists(target):
        os.makedirs(target)
    return target
