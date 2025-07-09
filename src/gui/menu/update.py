import tkinter as tk
from tkinter import messagebox
from src.common import config

class Update:
    def __init__(self, parent, **kwargs):
        # Add Update as a direct command to the menu bar, not a submenu
        parent.add_command(
            label='Update',
            command=self.show_update_confirmation
        )

    def show_update_confirmation(self):
        """Show confirmation dialog before checking for updates"""
        # Create custom dialog window
        dialog = tk.Toplevel()
        dialog.title("Check for Updates")
        dialog.geometry("400x200")
        dialog.resizable(False, False)
        dialog.transient()
        dialog.grab_set()
        
        # Inherit parent window's icon
        try:
            # Get the main window and copy its icon
            main_window = config.gui.root
            if main_window:
                # Try different methods to get and set the icon
                try:
                    # Method 1: Use the same PhotoImage icon as the main window
                    icon = tk.PhotoImage(file='assets/icon.png')
                    dialog.iconphoto(False, icon)
                    # Store reference to prevent garbage collection
                    dialog._icon = icon
                except:
                    try:
                        # Method 2: Try .ico file versions
                        import os
                        possible_icons = ['assets/funky.ico', 'assets/icon.ico', 'icon.ico']
                        for icon_path in possible_icons:
                            if os.path.exists(icon_path):
                                dialog.iconbitmap(icon_path)
                                break
                    except:
                        pass
        except:
            pass  # If all else fails, use default icon
        
        # Center the dialog
        dialog.update_idletasks()
        x = (dialog.winfo_screenwidth() // 2) - (400 // 2)
        y = (dialog.winfo_screenheight() // 2) - (200 // 2)
        dialog.geometry(f"400x200+{x}+{y}")
        
        # Result variable
        result = tk.StringVar()
        
        # Message text
        message = tk.Label(
            dialog,
            text="Are you sure you want to check for updates?\n\n"
                 "This will:\n"
                 "• Check for incoming changes from the remote repository\n"
                 "• Restart the program if updates are found\n"
                 "• Skip restart if only control folder files changed",
            justify="left",
            wraplength=350,
            pady=20
        )
        message.pack()
        
        # Button frame
        button_frame = tk.Frame(dialog)
        button_frame.pack(pady=10)
        
        # Proceed button
        proceed_btn = tk.Button(
            button_frame,
            text="Proceed",
            command=lambda: [result.set("proceed"), dialog.destroy()],
            width=10,
            bg="#4CAF50",
            fg="white"
        )
        proceed_btn.pack(side="left", padx=5)
        
        # Cancel button
        cancel_btn = tk.Button(
            button_frame,
            text="Cancel",
            command=lambda: [result.set("cancel"), dialog.destroy()],
            width=10
        )
        cancel_btn.pack(side="left", padx=5)
        
        # Set focus and default button
        proceed_btn.focus_set()
        dialog.bind('<Return>', lambda e: proceed_btn.invoke())
        dialog.bind('<Escape>', lambda e: cancel_btn.invoke())
        
        # Wait for dialog to close
        dialog.wait_window()
        
        # Check result and proceed if user clicked Proceed
        if result.get() == "proceed":
            # Run the update check and get the result
            update_result = config.bot.update_program()
            
            # Show appropriate message based on result
            if update_result == "UP_TO_DATE":
                messagebox.showinfo(
                    "Program Up to Date!",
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
            # If update_result is None or anything else, the program will restart
            # so no need to show a message

        # self.add_command(
        #     label='Restart Program',
        #     command=lambda: config.bot.update_program()
        # )
