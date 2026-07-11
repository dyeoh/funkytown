"""Window geometry, resize, drag, and maximize/minimize management."""

import tkinter as tk

from src.gui.theme import Theme


class WindowManager:
    """Manages window geometry, DPI scaling, resize handles, and drag behavior.

    Operates on a tk.Tk root window with overrideredirect(True).
    """

    BASE_RESOLUTIONS = {
        'DEFAULT': (900, 900),
        'Edit': (1500, 850),
    }

    def __init__(self, root: tk.Tk):
        self.root = root
        self._maximized = False
        self._normal_geometry = None
        self._drag_start_x = 0
        self._drag_start_y = 0
        self._resize_start_width = 0
        self._resize_start_height = 0
        self._resize_start_x = 0
        self._resize_start_y = 0
        self.RESOLUTIONS = self._calculate_resolutions()

    def center_window(self):
        """Center the window on screen."""
        self.root.update_idletasks()
        width = self.root.winfo_width()
        height = self.root.winfo_height()
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        x = (screen_width - width) // 2
        y = (screen_height - height) // 2
        self.root.geometry(f'+{x}+{y}')

    def set_geometry(self, geometry):
        """Set window geometry (size only, preserve position)."""
        self.root.geometry(geometry)

    def toggle_maximize(self, event=None):
        """Toggle between maximized and normal window state."""
        if self._maximized:
            if self._normal_geometry:
                self.root.geometry(self._normal_geometry)
            self._maximized = False
        else:
            self._normal_geometry = self.root.geometry()
            screen_width = self.root.winfo_screenwidth()
            screen_height = self.root.winfo_screenheight()
            self.root.geometry(f'{screen_width}x{screen_height-40}+0+0')
            self._maximized = True
        return self._maximized

    def minimize(self, event=None):
        """Minimize window to taskbar."""
        self.root.overrideredirect(False)
        self.root.iconify()
        self.root.bind('<Map>', self._on_restore)

    def _on_restore(self, event):
        """Handle window restore from minimized state."""
        self.root.unbind('<Map>')
        self.root.overrideredirect(True)

    # ------------------------------------------------------------------
    # Drag
    # ------------------------------------------------------------------
    def start_drag(self, event):
        """Start dragging the window."""
        self._drag_start_x = event.x_root - self.root.winfo_x()
        self._drag_start_y = event.y_root - self.root.winfo_y()

    def on_drag(self, event):
        """Handle window dragging."""
        if self._maximized:
            self.toggle_maximize()
        x = event.x_root - self._drag_start_x
        y = event.y_root - self._drag_start_y
        self.root.geometry(f'+{x}+{y}')

    # ------------------------------------------------------------------
    # Resize handles
    # ------------------------------------------------------------------
    def setup_resize_handles(self):
        """Create invisible resize grips on window edges and corner."""
        grip_size = 8

        self.resize_grip = tk.Frame(
            self.root, bg=Theme.COLORS['bg_tertiary'],
            width=grip_size, height=grip_size, cursor='size_nw_se',
        )
        self.resize_grip.place(relx=1.0, rely=1.0, anchor='se')
        self.resize_grip.bind('<Button-1>', self._start_resize_corner)
        self.resize_grip.bind('<B1-Motion>', self._on_resize_corner)

        self.resize_right = tk.Frame(self.root, width=4, cursor='size_we')
        self.resize_right.place(relx=1.0, y=32, relheight=1.0, height=-40, anchor='ne')
        self.resize_right.bind('<Button-1>', self._start_resize_right)
        self.resize_right.bind('<B1-Motion>', self._on_resize_right)

        self.resize_bottom = tk.Frame(self.root, height=4, cursor='size_ns')
        self.resize_bottom.place(x=0, rely=1.0, relwidth=1.0, width=-8, anchor='sw')
        self.resize_bottom.bind('<Button-1>', self._start_resize_bottom)
        self.resize_bottom.bind('<B1-Motion>', self._on_resize_bottom)

    def _start_resize_corner(self, event):
        self._resize_start_width = self.root.winfo_width()
        self._resize_start_height = self.root.winfo_height()
        self._resize_start_x = event.x_root
        self._resize_start_y = event.y_root

    def _on_resize_corner(self, event):
        delta_x = event.x_root - self._resize_start_x
        delta_y = event.y_root - self._resize_start_y
        new_width = max(600, self._resize_start_width + delta_x)
        new_height = max(600, self._resize_start_height + delta_y)
        self.root.geometry(f'{new_width}x{new_height}')

    def _start_resize_right(self, event):
        self._resize_start_width = self.root.winfo_width()
        self._resize_start_x = event.x_root

    def _on_resize_right(self, event):
        delta_x = event.x_root - self._resize_start_x
        new_width = max(600, self._resize_start_width + delta_x)
        self.root.geometry(f'{new_width}x{self.root.winfo_height()}')

    def _start_resize_bottom(self, event):
        self._resize_start_height = self.root.winfo_height()
        self._resize_start_y = event.y_root

    def _on_resize_bottom(self, event):
        delta_y = event.y_root - self._resize_start_y
        new_height = max(600, self._resize_start_height + delta_y)
        self.root.geometry(f'{self.root.winfo_width()}x{new_height}')

    # ------------------------------------------------------------------
    # DPI scaling
    # ------------------------------------------------------------------
    def _calculate_resolutions(self):
        """Calculate window sizes based on screen resolution for DPI scaling."""
        screen_height = self.root.winfo_screenheight()
        ref_height = 1080
        scale = screen_height / ref_height

        screen_width = self.root.winfo_screenwidth()
        resolutions = {}
        for name, (width, height) in self.BASE_RESOLUTIONS.items():
            scaled_width = min(int(width * scale), int(screen_width * 0.9))
            scaled_height = min(int(height * scale), int(screen_height * 0.9))
            resolutions[name] = f"{scaled_width}x{scaled_height}"
        return resolutions

    def resize_for_tab(self, tab_name: str):
        """Resize window for the given tab if not maximized."""
        if not self._maximized:
            target = self.RESOLUTIONS.get(tab_name, self.RESOLUTIONS['DEFAULT'])
            self.root.geometry(target)
