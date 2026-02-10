"""
GUI Interface Components for Auto Maple.

This module provides base widget classes and reusable UI components that
are used throughout the GUI. All components are styled with the dark theme
and support high DPI displays.

Classes:
    Frame: Themed tk.Frame with dark styling
    LabelFrame: Themed ttk.LabelFrame with accent-colored labels
    Tab: Frame that integrates with ttk.Notebook
    ScrollableFrame: Frame with built-in vertical scrolling
    MenuBarItem: Menu item for the main menu bar
    KeyBindings: Editable keybinding configuration panel
"""

import tkinter as tk
import keyboard as kb
from tkinter import ttk
from src.common import utils
from src.common.interfaces import Configurable
from src.gui.theme import Theme


class Frame(tk.Frame):
    """
    A themed tk.Frame with dark styling.
    
    Provides a consistent base container for grouping widgets.
    Automatically applies the dark theme background color.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to tk.Frame
    
    Attributes:
        parent: Reference to the parent widget
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self.parent = parent
        # Apply dark theme styling
        Theme.apply_to_frame(self)


class LabelFrame(ttk.LabelFrame):
    """
    A themed ttk.LabelFrame with accent-colored label.
    
    Used for grouping related widgets with a visible header.
    The label text is styled with the theme's accent color.
    
    Args:
        parent: Parent widget
        name: The label text to display
        **kwargs: Additional arguments passed to ttk.LabelFrame
    
    Attributes:
        parent: Reference to the parent widget
    """
    
    def __init__(self, parent, name, **kwargs):
        kwargs['text'] = name
        kwargs['labelanchor'] = tk.N  # Label at top-center
        super().__init__(parent, **kwargs)
        self.parent = parent


class Tab(Frame):
    """
    A Frame designed to be used as a tab in a ttk.Notebook.
    
    Automatically registers itself with the parent Notebook widget.
    
    Args:
        parent: Parent ttk.Notebook widget
        name: The tab label text
        **kwargs: Additional arguments passed to Frame
    """
    
    def __init__(self, parent, name, **kwargs):
        super().__init__(parent, **kwargs)
        parent.add(self, text=name)


class ScrollableFrame(Frame):
    """
    A Frame with built-in vertical scrolling support.
    
    Creates a canvas with a scrollbar and an interior frame where
    content can be placed. Supports mouse wheel scrolling.
    
    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to Frame
    
    Attributes:
        interior: The frame inside the scrollable area where widgets
                  should be added
    
    Example:
        scrollable = ScrollableFrame(parent)
        scrollable.pack(fill='both', expand=True)
        
        # Add widgets to the interior frame
        tk.Label(scrollable.interior, text="Content").pack()
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        
        # Create canvas for scrolling
        self.canvas = tk.Canvas(self, highlightthickness=0)
        Theme.apply_to_canvas(self.canvas)
        
        # Create vertical scrollbar
        self.scrollbar = tk.Scrollbar(self, orient='vertical', 
                                       command=self.canvas.yview)
        Theme.apply_to_scrollbar(self.scrollbar)
        
        # Create interior frame for content
        self.interior = Frame(self.canvas)
        
        # Create window inside canvas
        self.interior_id = self.canvas.create_window(
            (0, 0), window=self.interior, anchor='nw'
        )
        
        # Configure scrolling
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        
        # Layout
        self.scrollbar.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        
        # Bind events
        self.interior.bind('<Configure>', self._on_interior_configure)
        self.canvas.bind('<Configure>', self._on_canvas_configure)
        
        # Bind mouse wheel scrolling
        self.canvas.bind('<Enter>', self._bind_mousewheel)
        self.canvas.bind('<Leave>', self._unbind_mousewheel)
        
        # Fix focus for widgets inside Canvas.create_window().
        # On some Windows/tkinter configurations, widgets embedded in a
        # Canvas window don't receive focus on click. This binding on
        # the canvas ensures the actual clicked widget always gets focus.
        self.canvas.bind('<Button-1>', self._focus_widget_under_click)
    
    def _on_interior_configure(self, event):
        """Update scroll region when interior frame size changes."""
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))
    
    def _on_canvas_configure(self, event):
        """Resize interior frame width to match canvas."""
        self.canvas.itemconfig(self.interior_id, width=event.width)
    
    def _focus_widget_under_click(self, event):
        """Forward focus to the widget under the mouse click.
        
        On some Windows/tkinter configurations, widgets embedded inside
        a Canvas via create_window() don't receive focus on click.
        This identifies the actual widget under the cursor and gives
        it focus, so Entry fields, Checkbuttons, etc. become interactive.
        """
        widget = event.widget.winfo_containing(event.x_root, event.y_root)
        print(f"[ScrollableFrame] Click at ({event.x_root}, {event.y_root})")
        print(f"[ScrollableFrame]   event.widget = {event.widget.__class__.__name__} ({event.widget})")
        print(f"[ScrollableFrame]   widget_under = {widget.__class__.__name__ if widget else None} ({widget})")
        print(f"[ScrollableFrame]   is_canvas = {widget is self.canvas}")
        if widget is not None and widget is not self.canvas:
            try:
                widget.focus_set()
                print(f"[ScrollableFrame]   -> focus_set() OK on {widget.__class__.__name__}")
            except Exception as e:
                print(f"[ScrollableFrame]   -> focus_set() FAILED: {e}")
        else:
            print(f"[ScrollableFrame]   -> skipped focus (widget is None or canvas)")
    
    def _bind_mousewheel(self, event):
        """Bind mouse wheel when cursor enters the scrollable area."""
        self.canvas.bind_all('<MouseWheel>', self._on_mousewheel)
    
    def _unbind_mousewheel(self, event):
        """Unbind mouse wheel when cursor leaves the scrollable area."""
        self.canvas.unbind_all('<MouseWheel>')
    
    def _on_mousewheel(self, event):
        """Handle mouse wheel scrolling with DPI-aware speed."""
        # Only scroll if content is taller than visible area
        if self.interior.winfo_height() > self.canvas.winfo_height():
            # Scale scroll speed based on DPI for consistent feel
            scroll_units = int(-1 * (event.delta / 120) * max(1, Theme.SCALE))
            self.canvas.yview_scroll(scroll_units, 'units')

class MenuBarItem(tk.Menu):
    """
    A themed menu item for the main menu bar.
    
    Automatically registers itself as a cascade menu with the parent.
    Styled with the dark theme colors.
    
    Args:
        parent: Parent tk.Menu (the main menu bar)
        label: The menu label text
        **kwargs: Additional arguments passed to tk.Menu
    """
    
    def __init__(self, parent, label, **kwargs):
        super().__init__(parent, **kwargs)
        parent.add_cascade(label=label, menu=self)
        # Apply dark theme styling
        Theme.apply_to_menu(self)


class KeyBindings(LabelFrame):
    """
    A panel for viewing and editing keybindings.
    
    Displays a list of action-to-key mappings that can be interactively
    edited. Supports scrolling for long lists and provides save/reset
    functionality.
    
    Args:
        parent: Parent widget
        label: The panel header text
        target: A Configurable object containing the keybindings,
                or None to display a disabled state
        **kwargs: Additional arguments passed to LabelFrame
    
    Attributes:
        target: The Configurable object being edited
        displays: Dict mapping action names to StringVar display values
        forward: Dict mapping action names to key strings
        backward: Dict mapping key strings to action names
    """
    
    # Threshold for enabling scrollable view
    SCROLL_THRESHOLD = 27
    
    def __init__(self, parent, label, target, **kwargs):
        super().__init__(parent, label, **kwargs)
        
        # Validate target is Configurable if provided
        if target is not None:
            assert isinstance(target, Configurable)
        self.target = target
        self.long = False  # Whether to use scrollable view

        # State tracking for keybinding mappings
        self.displays = {}   # action -> StringVar for display
        self.forward = {}    # action -> key (current mappings)
        self.backward = {}   # key -> action (reverse lookup)
        self.prev_a = ''     # Previously edited action
        self.prev_k = ''     # Previously pressed key

        # Widget references
        self.contents = None
        self.container = None
        self.canvas = None
        self.scrollbar = None
        self.reset = None
        self.save = None
        
        # Build the UI
        self.create_edit_ui()

    def create_edit_ui(self):
        """
        Create or recreate the keybinding editor UI.
        
        Builds the list of keybinding entries based on the target's config.
        For long lists (>27 items), creates a scrollable container.
        """
        # Reset state
        self.displays = {}
        self.forward = {}
        self.backward = {}
        self.prev_a = ''
        self.prev_k = ''

        # Handle disabled state (no target)
        if self.target is None:
            self.contents = Frame(self)
            self.create_disabled_entry()
            self.contents.pack(side=tk.TOP, fill=tk.BOTH, expand=True, 
                             padx=Theme.PADDING['small'], pady=Theme.PADDING['small'])
            return

        # Determine if scrolling is needed
        if len(self.target.config) > self.SCROLL_THRESHOLD:
            self.long = True
            self._create_scrollable_container()
        else:
            self.long = False
            self.contents = Frame(self)
            self.contents.pack(side=tk.TOP, fill=tk.BOTH, expand=True, 
                             padx=Theme.PADDING['small'], pady=Theme.PADDING['small'])

        # Create entry rows for each keybinding
        for action, key in self.target.config.items():
            self.forward[action] = key
            self.backward[key] = action
            self.create_entry(action, key)
        self.focus()

        # Create control buttons
        self._create_control_buttons()
    
    def _create_scrollable_container(self):
        """Create a scrollable container for long keybinding lists."""
        # Calculate scaled dimensions
        container_width = int(354 * Theme.SCALE)
        container_height = int(650 * Theme.SCALE)
        
        self.container = Frame(self, width=container_width, height=container_height)
        self.container.pack(side=tk.TOP, fill=tk.BOTH, expand=True, 
                           padx=(Theme.PADDING['small'], 0))
        self.container.pack_propagate(False)
        
        # Create canvas for scrolling
        self.canvas = tk.Canvas(self.container, highlightthickness=0)
        Theme.apply_to_canvas(self.canvas)
        
        # Create scrollbar
        self.scrollbar = tk.Scrollbar(self.container, command=self.canvas.yview)
        Theme.apply_to_scrollbar(self.scrollbar)
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # Create contents frame inside canvas
        self.contents = Frame(self.canvas)
        self.contents.bind(
            '<Configure>',
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        self.canvas.create_window((0, 0), window=self.contents, anchor=tk.NW)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
    
    def _create_control_buttons(self):
        """Create Reset and Save buttons."""
        self.reset = tk.Button(self, text='Reset', 
                              command=self.refresh_edit_ui, takefocus=False)
        Theme.apply_to_button(self.reset, secondary=True)
        self.reset.pack(side=tk.LEFT, padx=Theme.PADDING['small'], 
                       pady=Theme.PADDING['small'])
        
        self.save = tk.Button(self, text='Save', 
                             command=self.save_keybindings, takefocus=False)
        Theme.apply_to_button(self.save)
        self.save.pack(side=tk.RIGHT, padx=Theme.PADDING['small'], 
                      pady=Theme.PADDING['small'])

    def refresh_edit_ui(self):
        """Reset the UI to match the current target configuration."""
        self.destroy_contents()
        self.create_edit_ui()

    def destroy_contents(self):
        """Clean up all UI elements before rebuilding."""
        self.contents.destroy()
        if self.reset:
            self.reset.destroy()
        if self.save:
            self.save.destroy()
        if self.long:
            self.container.destroy()
            self.canvas.destroy()
            self.scrollbar.destroy()

    @utils.run_if_disabled('\n[!] Cannot save key bindings while Auto Maple is enabled')
    def save_keybindings(self):
        """
        Save the current keybinding configuration to file.
        
        Validates that all actions have keys assigned before saving.
        Prints status messages for the user.
        """
        utils.print_separator()
        print(f"[~] Saving key bindings to '{self.target.TARGET}':")

        failures = 0
        for action, key in self.forward.items():
            if key != '':
                self.target.config[action] = key
            else:
                print(f" !  Action '{action}' was not bound to a key")
                failures += 1

        self.target.save_config()
        if failures == 0:
            print(' ~  Successfully saved all key bindings')
        else:
            print(f' ~  Successfully saved all except for {failures} key bindings')
        self.refresh_edit_ui()

    def create_entry(self, action, key):
        """
        Create an input row for a single keybinding.
        
        The row consists of a disabled entry showing the action name,
        and an editable entry for capturing the key press.
        
        Args:
            action: The action name (e.g., "jump", "attack")
            key: The currently assigned key string
        """
        display_var = tk.StringVar(value=key)
        self.displays[action] = display_var

        # Create row container
        row = Frame(self.contents, highlightthickness=0)
        row.pack(expand=True, fill='x')

        # Action label (read-only)
        label = tk.Entry(row)
        label.grid(row=0, column=0, sticky=tk.EW)
        label.insert(0, action)
        label.config(state=tk.DISABLED)
        Theme.apply_to_entry(label, disabled=True)

        def on_key_press(_):
            """Handle key press events to capture the new binding."""
            k = kb.read_key()
            # Reset state if switching to a different action
            if action != self.prev_a:
                self.prev_k = ''
                self.prev_a = action
            # Only update if key changed
            if k != self.prev_k:
                # Remove old mapping
                prev_key = self.forward[action]
                self.backward.pop(prev_key, None)
                # Handle key collision - clear other action using this key
                if k in self.backward:
                    prev_action = self.backward[k]
                    self.forward[prev_action] = ''
                    self.displays[prev_action].set('')
                # Set new mapping
                display_var.set(k)
                self.forward[action] = k
                self.backward[k] = action
                self.prev_k = k

        def validate(d):
            """
            Validation function that blocks user typing but allows StringVar set().
            
            Args:
                d: Validation type (-1 for forced/programmatic change)
            
            Returns:
                True only for programmatic changes
            """
            return d == '-1'

        # Key entry field
        reg = (self.register(validate), '%d')
        entry = tk.Entry(row, textvariable=display_var,
                        validate='key', validatecommand=reg,
                        takefocus=False)
        entry.bind('<KeyPress>', on_key_press)
        entry.grid(row=0, column=1, sticky=tk.EW)
        Theme.apply_to_entry(entry)

    def create_disabled_entry(self):
        """
        Create a disabled placeholder row.
        
        Used when no target is configured or to show empty state.
        """
        row = Frame(self.contents, highlightthickness=0)
        row.pack(expand=True, fill='x')

        label = tk.Entry(row)
        label.grid(row=0, column=0, sticky=tk.EW)
        label.config(state=tk.DISABLED)
        Theme.apply_to_entry(label, disabled=True)

        entry = tk.Entry(row)
        entry.grid(row=0, column=1, sticky=tk.EW)
        entry.config(state=tk.DISABLED)
        Theme.apply_to_entry(entry, disabled=True)
