"""
Update Menu.

Provides functionality to check for and apply application updates
from the remote git repository.
"""

import tkinter as tk
from tkinter import messagebox
from src.common import config
from src.gui.theme import Theme


class Update:
    """
    Update command handler for checking application updates.
    
    Provides the 'Update' functionality that checks for incoming
    changes from the git repository and optionally restarts the
    application to apply them.
    
    Args:
        parent: Parent menu (can be None if used standalone)
        **kwargs: Additional arguments (unused)
    """
    
    def __init__(self, parent=None, **kwargs):
        # If parent is provided and is a tk.Menu, add command to it
        if parent is not None and hasattr(parent, 'add_command'):
            parent.add_command(
                label='Update',
                command=self.show_update_confirmation
            )

    def show_update_confirmation(self):
        """
        Show confirmation dialog before checking for updates.
        
        Displays a dialog explaining what will happen, then
        proceeds with the update check if confirmed.
        """
        # Create custom dialog window
        dialog = tk.Toplevel()
        dialog.title("Check for Updates")
        
        # Scale dialog size for DPI
        dialog_width = int(400 * Theme.SCALE)
        dialog_height = int(200 * Theme.SCALE)
        dialog.geometry(f"{dialog_width}x{dialog_height}")
        dialog.resizable(False, False)
        dialog.transient()
        dialog.grab_set()
        
        # Apply dark theme background
        dialog.configure(bg=Theme.COLORS['bg_secondary'])
        
        # Try to set window icon
        try:
            icon = tk.PhotoImage(file='assets/icon.png')
            dialog.iconphoto(False, icon)
            dialog._icon = icon  # Prevent garbage collection
        except:
            pass
        
        # Center the dialog on screen
        dialog.update_idletasks()
        x = (dialog.winfo_screenwidth() // 2) - (dialog_width // 2)
        y = (dialog.winfo_screenheight() // 2) - (dialog_height // 2)
        dialog.geometry(f"{dialog_width}x{dialog_height}+{x}+{y}")
        
        # Result variable
        result = tk.StringVar()
        
        # Message text with dark theme styling
        message = tk.Label(
            dialog,
            text="Are you sure you want to check for updates?\n\n"
                 "This will:\n"
                 "• Check for incoming changes from the remote repository\n"
                 "• Restart the program if updates are found\n"
                 "• Skip restart if only control folder files changed",
            justify="left",
            wraplength=int(350 * Theme.SCALE),
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default']
        )
        message.pack(pady=int(20 * Theme.SCALE))
        
        # Button frame
        button_frame = tk.Frame(dialog, bg=Theme.COLORS['bg_secondary'])
        button_frame.pack(pady=int(10 * Theme.SCALE))
        
        # Proceed button (styled with accent color)
        proceed_btn = tk.Button(
            button_frame,
            text="Proceed",
            command=lambda: [result.set("proceed"), dialog.destroy()],
            width=10
        )
        Theme.apply_to_button(proceed_btn)
        proceed_btn.pack(side="left", padx=Theme.PADDING['small'])
        
        # Cancel button (secondary style)
        cancel_btn = tk.Button(
            button_frame,
            text="Cancel",
            command=lambda: [result.set("cancel"), dialog.destroy()],
            width=10
        )
        Theme.apply_to_button(cancel_btn, secondary=True)
        cancel_btn.pack(side="left", padx=Theme.PADDING['small'])
        
        # Set focus and keyboard bindings
        proceed_btn.focus_set()
        dialog.bind('<Return>', lambda e: proceed_btn.invoke())
        dialog.bind('<Escape>', lambda e: cancel_btn.invoke())
        
        # Wait for dialog to close
        dialog.wait_window()
        
        # Process result
        if result.get() == "proceed":
            self._perform_update()
    
    def _perform_update(self):
        """
        Perform the actual update check and show result.
        """
        update_result = config.bot.update_program()
        
        if update_result == "UP_TO_DATE":
            messagebox.showinfo(
                "Program Up to Date",
                "The program is already up to date.\n\n"
                "No incoming changes were found from the remote repository.",
                icon="info"
            )
        elif update_result == "ERROR":
            messagebox.showerror(
                "Update Check Failed",
                "An error occurred while checking for updates.\n\n"
                "Please check the console output for more details.",
                icon="error"
            )
        # If result is None or other, program will restart
