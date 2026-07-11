"""System tray icon and menu using pystray."""

import threading

import pystray
from PIL import Image


class SystemTray:
    """System tray icon with Show/Quit menu.

    Args:
        root: The tk.Tk root window.
        icon_path: Path to the tray icon image.
    """

    def __init__(self, root, icon_path='assets/app/icon.png'):
        self.root = root
        self._icon = None

        try:
            tray_image = Image.open(icon_path)
        except Exception:
            tray_image = Image.new('RGB', (64, 64), color='#fe8019')

        menu = pystray.Menu(
            pystray.MenuItem('Show', self._show_from_tray, default=True),
            pystray.MenuItem('Quit', self._quit_from_tray),
        )

        self._icon = pystray.Icon('funkytown', tray_image, 'funkytown', menu)
        tray_thread = threading.Thread(target=self._icon.run, daemon=True)
        tray_thread.start()

    def hide_to_tray(self):
        """Hide the window to system tray."""
        self.root.withdraw()

    def stop(self):
        """Stop the tray icon."""
        if self._icon:
            self._icon.stop()

    def _show_from_tray(self, icon=None, item=None):
        """Show the window from system tray."""
        self.root.after(0, self._restore_window)

    def _restore_window(self):
        """Restore window visibility (called on main thread)."""
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _quit_from_tray(self, icon=None, item=None):
        """Quit the application from system tray."""
        self._icon.stop()
        self.root.after(0, self.root.destroy)
