"""
Main Menu Bar.

Provides a custom themed menu bar with:
- File menu: Load/save routines and command books
- Update menu: Check for application updates

The menu bar uses a Frame-based design for full Gruvbox theming,
positioned below the custom title bar.
"""

import tkinter as tk
from src.gui.menu.file import File
from src.gui.menu.update import Update
from src.gui.theme import Theme


class Menu(tk.Frame):
    """
    Custom themed menu bar using Frames instead of tk.Menu.
    
    This allows full control over styling and positioning, including
    Gruvbox dark theme colors. The menu bar sits below the custom
    title bar and provides dropdown menus for File operations and
    Update checking.
    
    Args:
        parent: The root window
        **kwargs: Additional arguments passed to tk.Frame
    
    Attributes:
        file (File): File menu for loading/saving
        _open_menu: Currently open dropdown menu
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, bg=Theme.COLORS['bg_secondary'], **kwargs)
        
        self._open_menu = None
        self._menu_buttons = []
        
        # Create File menu button and dropdown
        self._create_file_menu()
        
        # Create Update menu button
        self._create_update_menu()
        
        # Close menus when clicking elsewhere
        parent.bind('<Button-1>', self._close_menus_on_click, add='+')
    
    def _create_menu_button(self, text, command=None):
        """
        Create a styled menu bar button.
        
        Args:
            text: Button label text
            command: Function to call on click
            
        Returns:
            tk.Label: The styled menu button
        """
        btn = tk.Label(
            self,
            text=text,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            padx=12,
            pady=4
        )
        btn.pack(side='left')
        
        # Hover effects
        btn.bind('<Enter>', lambda e: btn.config(bg=Theme.COLORS['bg_tertiary']))
        btn.bind('<Leave>', lambda e: self._on_button_leave(btn))
        
        if command:
            btn.bind('<Button-1>', command)
        
        self._menu_buttons.append(btn)
        return btn
    
    def _on_button_leave(self, btn):
        """Handle mouse leaving a menu button."""
        # Keep highlighted if this button's menu is open
        if not (hasattr(btn, '_menu') and btn._menu == self._open_menu):
            btn.config(bg=Theme.COLORS['bg_secondary'])
    
    def _create_file_menu(self):
        """Create the File menu button and dropdown."""
        self._file_btn = self._create_menu_button('File')
        self._file_btn.bind('<Button-1>', self._toggle_file_menu)
        
        # Create dropdown menu (hidden by default)
        self._file_dropdown = tk.Menu(
            self.winfo_toplevel(),
            tearoff=0,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['bg'],
            font=Theme.FONTS['default'],
            relief='flat',
            borderwidth=1
        )
        
        # Store reference for menu tracking
        self._file_btn._menu = self._file_dropdown
        
        # Create File menu handler (for callbacks)
        self.file = File(self._file_dropdown, tearoff=0)
    
    def _toggle_file_menu(self, event=None):
        """Toggle the File dropdown menu visibility."""
        if self._open_menu == self._file_dropdown:
            self._close_menus()
        else:
            self._close_menus()
            self._show_dropdown(self._file_btn, self._file_dropdown)
    
    def _create_update_menu(self):
        """Create the Update menu button."""
        self._update_btn = self._create_menu_button('Update')
        self._update_handler = Update(None)  # Handler only, no menu
        self._update_btn.bind('<Button-1>', lambda e: self._on_update_click())
    
    def _on_update_click(self):
        """Handle Update button click."""
        self._close_menus()
        self._update_handler.show_update_confirmation()
    
    def _show_dropdown(self, button, menu):
        """
        Show a dropdown menu below the specified button.
        
        Args:
            button: The menu bar button widget
            menu: The dropdown menu to show
        """
        # Calculate position below the button
        x = button.winfo_rootx()
        y = button.winfo_rooty() + button.winfo_height()
        
        # Show the menu
        menu.post(x, y)
        self._open_menu = menu
        
        # Keep button highlighted
        button.config(bg=Theme.COLORS['bg_tertiary'])
    
    def _close_menus(self):
        """Close any open dropdown menus."""
        if self._open_menu:
            self._open_menu.unpost()
            self._open_menu = None
        
        # Reset all button backgrounds
        for btn in self._menu_buttons:
            btn.config(bg=Theme.COLORS['bg_secondary'])
    
    def _close_menus_on_click(self, event):
        """Close menus when clicking outside them."""
        # Check if click was on a menu button
        widget = event.widget
        if widget in self._menu_buttons:
            return  # Let the button handler deal with it
        
        # Check if click was on the dropdown
        try:
            if self._open_menu and str(widget).startswith(str(self._open_menu)):
                return
        except:
            pass
        
        self._close_menus()
