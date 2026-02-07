"""
Edit Tab - Routine Editor.

This tab allows users to create and modify routines by:
- Viewing and editing routine components (Points, Labels, etc.)
- Managing commands attached to Points
- Recording player positions for new Points
- Visualizing Point locations on the minimap

The layout is designed for efficient routine editing workflow.
"""

from src.common import config
import inspect
import tkinter as tk
from src.routine.components import Point, Command
from src.gui.edit.minimap import Minimap
from src.gui.edit.record import Record
from src.gui.edit.routine import Routine
from src.gui.edit.status import Status
from src.gui.interfaces import Tab, Frame, LabelFrame
from src.gui.theme import Theme


class Edit(Tab):
    """
    The routine editing tab.
    
    Layout:
        - Left: Routine components and commands lists with controls
        - Center: Component/Command editor panel
        - Right: Minimap, Status, and Recorded positions
    
    Args:
        parent: Parent ttk.Notebook widget
        **kwargs: Additional arguments passed to Tab
    
    Attributes:
        minimap (Minimap): Minimap display for Point visualization
        status (Status): Current command book status
        record (Record): List of recorded player positions
        routine (Routine): Component and command lists
        editor (Editor): Property editor for selected items
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Edit', **kwargs)

        # Configure grid for three-column layout
        self.columnconfigure(0, weight=1)  # Left spacer
        self.columnconfigure(1, weight=0)  # Routine lists
        self.columnconfigure(2, weight=0)  # Editor
        self.columnconfigure(3, weight=0)  # Info panels
        self.columnconfigure(4, weight=1)  # Right spacer
        self.rowconfigure(0, weight=1)     # Allow vertical expansion

        # Recorded positions panel - shows recent player positions
        self.record = Record(self)
        self.record.grid(row=2, column=3, sticky=tk.NSEW, 
                        padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])

        # Minimap panel - shows Point locations visually
        self.minimap = Minimap(self)
        self.minimap.grid(row=0, column=3, sticky=tk.NSEW, 
                         padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])

        # Status panel - shows current command book
        self.status = Status(self)
        self.status.grid(row=1, column=3, sticky=tk.NSEW, 
                        padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])

        # Routine panel - component and command lists
        self.routine = Routine(self)
        self.routine.grid(row=0, column=1, rowspan=3, sticky=tk.NSEW, 
                         padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])

        # Editor panel - edit properties of selected items
        self.editor = Editor(self)
        self.editor.grid(row=0, column=2, rowspan=3, sticky=tk.NSEW, 
                        padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])


class Editor(LabelFrame):
    """
    Property editor panel for routine components.
    
    Displays and allows editing of the currently selected Component's
    or Command's properties. Also provides UI for creating new items.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    
    Attributes:
        vars (dict): StringVar instances for each editable property
        contents (Frame): Container for the editor UI elements
    """
    
    # Minimum width for the editor panel (scaled)
    BASE_MIN_WIDTH = 350
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Editor', **kwargs)

        # Set minimum width (scaled for DPI)
        min_width = int(self.BASE_MIN_WIDTH * Theme.SCALE)
        self.columnconfigure(0, minsize=min_width)

        self.vars = {}
        self.contents = None
        self.create_default_state()

    def reset(self):
        """Reset the Editor UI to its default state."""
        self.contents.destroy()
        self.create_default_state()

    def create_default_state(self):
        """Create the default 'nothing selected' state."""
        self.vars = {}

        self.contents = Frame(self)
        self.contents.grid(row=0, column=0, sticky=tk.EW, padx=Theme.PADDING['small'])

        # Title showing current state
        title = tk.Entry(self.contents, justify=tk.CENTER)
        Theme.apply_to_entry(title, disabled=True)
        title.pack(expand=True, fill='x', pady=(Theme.PADDING['small'], Theme.PADDING['tiny']))
        title.insert(0, 'Nothing selected')
        title.config(state=tk.DISABLED)

        self.create_disabled_entry()

    def create_disabled_entry(self):
        """Create a disabled placeholder entry row."""
        row = Frame(self.contents, highlightthickness=0)
        row.pack(expand=True, fill='x')

        label = tk.Entry(row)
        Theme.apply_to_entry(label, disabled=True)
        label.pack(side=tk.LEFT, expand=True, fill='x')
        label.config(state=tk.DISABLED)

        entry = tk.Entry(row)
        Theme.apply_to_entry(entry, disabled=True)
        entry.pack(side=tk.RIGHT, expand=True, fill='x')
        entry.config(state=tk.DISABLED)

    def create_entry(self, key, value):
        """
        Create an input row for a single Component attribute.
        
        Args:
            key: The attribute name
            value: The current attribute value
        """
        self.vars[key] = tk.StringVar(value=str(value))

        row = Frame(self.contents, highlightthickness=0)
        row.pack(expand=True, fill='x')

        # Property name (read-only)
        label = tk.Entry(row)
        Theme.apply_to_entry(label, disabled=True)
        label.pack(side=tk.LEFT, expand=True, fill='x')
        label.insert(0, key)
        label.config(state=tk.DISABLED)

        # Property value (editable)
        entry = tk.Entry(row, textvariable=self.vars[key])
        Theme.apply_to_entry(entry)
        entry.pack(side=tk.RIGHT, expand=True, fill='x')

    def create_edit_ui(self, arr, i, func):
        """
        Creates a UI to edit existing routine Components.
        :param arr:     List of Components to choose from.
        :param i:       The index to choose.
        :param func:    When called, creates a function that can be bound to the button.
        :return:        None
        """

        self.contents.destroy()
        self.vars = {}
        self.contents = Frame(self)
        self.contents.grid(row=0, column=0, sticky=tk.EW, padx=5)

        title = tk.Entry(self.contents, justify=tk.CENTER)
        title.pack(expand=True, fill='x', pady=(5, 2))
        title.insert(0, f"Editing {arr[i].__class__.__name__}")
        title.config(state=tk.DISABLED)

        if len(arr[i].kwargs) > 0:
            for key, value in arr[i].kwargs.items():
                self.create_entry(key, value)
            button = tk.Button(self.contents, text='Save', command=func(arr, i, self.vars))
            button.pack(pady=5)
        else:
            self.create_disabled_entry()

    def create_add_prompt(self):
        """Creates a UI that asks the user to select a class to create."""

        self.contents.destroy()
        self.vars = {}
        self.contents = Frame(self)
        self.contents.grid(row=0, column=0, sticky=tk.EW, padx=5)

        title = tk.Entry(self.contents, justify=tk.CENTER)
        title.pack(expand=True, fill='x', pady=(5, 2))
        title.insert(0, f"Creating new ...")
        title.config(state=tk.DISABLED)

        options = config.routine.get_all_components()
        var = tk.StringVar(value=tuple(options.keys()))

        def update_search(*_):
            value = input_var.get().strip().lower()
            if value == '':
                var.set(tuple(options.keys()))
            else:
                new_options = []
                for key in options:
                    if key.lower().startswith(value):
                        new_options.append(key)
                var.set(new_options)

        def on_entry_return(e):
            value = e.widget.get().strip().lower()
            if value in options:
                self.create_add_ui(options[value], sticky=True)
            else:
                print(f"\n[!] '{value}' is not a valid Component.")

        def on_entry_down(_):
            display.focus()
            display.selection_set(0)

        def on_display_submit(e):
            w = e.widget
            selects = w.curselection()
            if len(selects) > 0:
                value = w.get(int(selects[0]))
                if value in options:
                    self.create_add_ui(options[value], sticky=True)

        def on_display_up(e):
            selects = e.widget.curselection()
            if len(selects) > 0 and int(selects[0]) == 0:
                user_input.focus()

        # Search bar
        input_var = tk.StringVar()
        user_input = tk.Entry(self.contents, textvariable=input_var)
        user_input.pack(expand=True, fill='x')
        user_input.insert(0, 'Search for a component')
        user_input.bind('<FocusIn>', lambda _: user_input.selection_range(0, 'end'))
        user_input.bind('<Return>', on_entry_return)
        user_input.bind('<Down>', on_entry_down)
        input_var.trace('w', update_search)         # Show filtered results in real time
        user_input.focus()

        # Display search results
        results = Frame(self.contents)
        results.pack(expand=True, fill='both', pady=(1, 0))

        scroll = tk.Scrollbar(results)
        scroll.pack(side=tk.RIGHT, fill='both')

        display = tk.Listbox(results, listvariable=var,
                             activestyle='none',
                             yscrollcommand=scroll.set)
        display.bind('<Double-1>', on_display_submit)
        display.bind('<Return>', on_display_submit)
        display.bind('<Up>', on_display_up)
        display.pack(side=tk.LEFT, expand=True, fill='both')

        scroll.config(command=display.yview)

    def create_add_ui(self, component, sticky=False, kwargs=None):
        """
        Creates a UI that edits the parameters of a new COMPONENT instance, and allows
        the user to add this newly created Component to the current routine.
        :param component:   The class to create an instance of.
        :param sticky:      If True, prevents other UI elements from overwriting this one.
        :param kwargs:      Custom arguments for the new object.
        :return:            None
        """

        # Prevent Components and Commands from overwriting this UI
        if sticky:
            routine = self.parent.routine
            routine.components.unbind_select()
            routine.commands.unbind_select()

        self.contents.destroy()
        self.vars = {}
        self.contents = Frame(self)
        self.contents.grid(row=0, column=0, sticky=tk.EW, padx=5)

        title = tk.Entry(self.contents, justify=tk.CENTER)
        title.pack(expand=True, fill='x', pady=(5, 2))
        title.insert(0, f"Creating new {component.__name__}")
        title.config(state=tk.DISABLED)

        sig = inspect.getfullargspec(component.__init__)
        if sig.defaults is None:
            diff = len(sig.args)
        else:
            diff = len(sig.args) - len(sig.defaults)

        # Populate args
        if kwargs is None:
            kwargs = {}
        for i in range(diff):
            arg = sig.args[i]
            if arg != 'self' and arg not in kwargs:
                kwargs[sig.args[i]] = ''

        # Populate kwargs
        for i in range(diff, len(sig.args)):
            kwargs[sig.args[i]] = sig.defaults[i-diff]

        if len(kwargs) > 0:
            for key, value in kwargs.items():
                self.create_entry(key, value)
        else:
            self.create_disabled_entry()

        controls = Frame(self.contents)
        controls.pack(expand=True, fill='x')

        add_button = tk.Button(controls, text='Add', command=self.add(component))
        if sticky:          # Only create 'cancel' button if stickied
            add_button.pack(side=tk.RIGHT, pady=5)
            cancel_button = tk.Button(controls, text='Cancel', command=self.cancel, takefocus=False)
            cancel_button.pack(side=tk.LEFT, pady=5)
        else:
            add_button.pack(pady=5)

    def cancel(self):
        """Button callback that exits the current Component creation UI."""

        routine = self.parent.routine
        routine.components.bind_select()
        routine.commands.bind_select()
        self.update_display()

    def add(self, component):
        """Returns a Button callback that appends the current Component to the routine."""

        def f():
            new_kwargs = {k: v.get() for k, v in self.vars.items()}
            selects = self.parent.routine.components.listbox.curselection()

            try:
                obj = component(**new_kwargs)
                if isinstance(obj, Command):
                    if len(selects) > 0:
                        index = int(selects[0])
                        if isinstance(config.routine[index], Point):
                            config.routine.append_command(index, obj)
                            self.parent.routine.commands.update_display()
                            self.cancel()
                        else:
                            print(f"\n[!] Error while adding Command: currently selected Component is not a Point.")
                    else:
                        print(f"\n[!] Error while adding Command: no Point is currently selected.")
                else:
                    config.routine.append_component(obj)
                    self.cancel()
            except (ValueError, TypeError) as e:
                print(f"\n[!] Found invalid arguments for '{component.__name__}':")
                print(f"{' ' * 4} -  {e}")
        return f

    def update_display(self):
        """
        Displays an edit UI for the currently selected Command if there is one, otherwise
        displays an edit UI for the current Component. If nothing is selected, displays the
        default UI.
        """

        routine = self.parent.routine
        components = routine.components.listbox.curselection()
        commands = routine.commands.listbox.curselection()
        if len(components) > 0:
            p_index = int(components[0])
            if len(commands) > 0:
                c_index = int(commands[0])
                self.create_edit_ui(config.routine[p_index].commands, c_index,
                                    routine.commands.update_obj)
            else:
                self.create_edit_ui(config.routine, p_index,
                                    routine.components.update_obj)
        else:
            self.contents.destroy()
            self.create_default_state()
