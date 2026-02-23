"""
User-friendly GUI to interact with Auto Maple.

Thin orchestrator that composes WindowManager, TitleBar, SystemTray,
and the tabbed content panels (View, Logs, Edit, Settings).
"""

import time
import threading
import tkinter as tk
from tkinter import ttk

from src.common import config, settings
from src.gui import Menu, View, Logs, Edit, Settings
from src.gui.theme import Theme
from src.gui.window_manager import WindowManager
from src.gui.title_bar import TitleBar
from src.gui.system_tray import SystemTray


class GUI:
    """Main GUI controller for Auto Maple.

    Composes window management, title bar, system tray, and tabbed panels.
    """

    DISPLAY_FRAME_RATE = 30

    def __init__(self):
        config.gui = self

        self.root = tk.Tk()
        self.root.overrideredirect(True)
        Theme.init(self.root)

        # Window management (geometry, resize, drag, DPI scaling)
        self._wm = WindowManager(self.root)

        # Window icon
        try:
            icon = tk.PhotoImage(file='assets/app/icon.png')
            self.root.iconphoto(False, icon)
            self._icon = icon
        except tk.TclError:
            self._icon = None

        self.root.minsize(600, 600)
        self.root.grid_rowconfigure(2, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        # Title bar (custom dark bar with controls)
        self._title_bar = TitleBar(
            self.root, self._wm,
            on_close=self._quit_application,
        )

        # System tray
        self._tray = SystemTray(self.root)

        # Menu bar
        self.menu = Menu(self.root)
        self.menu.grid(row=1, column=0, sticky='ew')

        # Content area
        self.routine_var = tk.StringVar()
        self.content_frame = tk.Frame(self.root, bg=Theme.COLORS['bg'])
        self.content_frame.grid(row=2, column=0, sticky='nsew')
        self.content_frame.grid_rowconfigure(0, weight=1)
        self.content_frame.grid_columnconfigure(0, weight=1)

        # Tabs
        self.navigation = ttk.Notebook(self.content_frame)
        self.view = View(self.navigation)
        self.logs = Logs(self.navigation)
        self.edit = Edit(self.navigation)
        self.settings = Settings(self.navigation)
        self.navigation.pack(expand=True, fill='both')
        self.navigation.bind('<<NotebookTabChanged>>', self._resize_window)

        # Initial geometry
        self.root.update_idletasks()
        self._wm.set_geometry(self._wm.RESOLUTIONS['DEFAULT'])
        self._wm.center_window()
        self.root.focus()
        self._wm.setup_resize_handles()

        # Device calibration popup after GUI is visible
        self.root.after(800, self._show_device_calibration)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def set_routine(self, arr):
        """Update the routine display variable."""
        self.routine_var.set(arr)

    def clear_routine_info(self):
        """Clear routine information across all GUI panels."""
        self.view.details.clear_info()
        self.view.status.set_routine('')
        self.edit.minimap.redraw()
        self.edit.routine.commands.clear_contents()
        self.edit.routine.commands.update_display()
        self.edit.editor.reset()

    def start(self):
        """Start GUI and background threads. Blocks until window is closed."""
        display_thread = threading.Thread(target=self._display_minimap, daemon=True)
        display_thread.start()

        layout_thread = threading.Thread(target=self._save_layout, daemon=True)
        layout_thread.start()

        self.root.mainloop()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------
    def _resize_window(self, e):
        """Resize window when a different tab is selected."""
        nav = e.widget
        curr_id = nav.select()
        nav.nametowidget(curr_id).focus()
        page = nav.tab(curr_id, 'text')
        self._wm.resize_for_tab(page)

    def _show_device_calibration(self):
        """Show device calibration popup on startup if not frozen."""
        from src.gui.settings.devices import show_startup_calibration
        show_startup_calibration(self.root, on_complete=self._on_calibration_complete)

    def _on_calibration_complete(self):
        """Refresh device settings panel after calibration."""
        if hasattr(self, 'settings') and hasattr(self.settings, 'devices'):
            self.settings.devices.refresh()

    def _quit_application(self):
        """Clean shutdown of the application."""
        if hasattr(self, 'logs'):
            self.logs.restore_streams()
        self._tray.stop()
        _cleanup_system_hooks()
        self.root.destroy()

    def _display_minimap(self):
        """Background thread: update minimap display at fixed frame rate."""
        delay = 1 / self.DISPLAY_FRAME_RATE
        while True:
            self.view.minimap.display_minimap()
            time.sleep(delay)

    def _save_layout(self):
        """Background thread: periodically save layout to disk."""
        while True:
            if config.layout is not None:
                config.layout.save()
            time.sleep(5)


def _cleanup_system_hooks():
    """Clean up interception driver handles on exit.

    Closes kernel handles to prevent orphaned filters that block keyboard input.
    """
    try:
        import interception
        if hasattr(interception, 'inputs') and hasattr(interception.inputs, 'interception'):
            interception.inputs.interception._destroy_context()
    except Exception:
        pass


if __name__ == '__main__':
    gui = GUI()
    gui.start()
