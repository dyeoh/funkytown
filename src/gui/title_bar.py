"""Custom title bar with window controls and drag support."""

import tkinter as tk
from src.gui.theme import Theme


def get_version():
    """Read version from pyproject.toml."""
    try:
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib
        with open('pyproject.toml', 'rb') as f:
            data = tomllib.load(f)
            return data.get('project', {}).get('version', '0.0.0')
    except Exception:
        return '0.0.0'


class TitleBar:
    """Custom dark title bar with minimize/maximize/close and drag support.

    Args:
        root: The tk.Tk root window.
        window_manager: WindowManager instance for geometry operations.
        on_close: Callback invoked when close button is clicked.
        icon_path: Optional path to the window icon PNG.
    """

    def __init__(self, root: tk.Tk, window_manager, on_close, icon_path='assets/app/icon.png'):
        self.root = root
        self._wm = window_manager
        self._on_close = on_close

        self.frame = tk.Frame(root, bg=Theme.COLORS['bg_secondary'], height=32)
        self.frame.grid(row=0, column=0, sticky='ew')
        self.frame.grid_columnconfigure(1, weight=1)

        # Icon
        self._small_icon = None
        try:
            small_icon = tk.PhotoImage(file=icon_path).subsample(4, 4)
            self._small_icon = small_icon
            icon_label = tk.Label(self.frame, image=small_icon, bg=Theme.COLORS['bg_secondary'])
            icon_label.grid(row=0, column=0, padx=(8, 4), pady=4)
        except Exception:
            pass

        # Title label
        version = get_version()
        self.title_label = tk.Label(
            self.frame, text=f'funkytown {version}',
            bg=Theme.COLORS['bg_secondary'], fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
        )
        self.title_label.grid(row=0, column=1, sticky='w', padx=4)

        # Window controls
        btn_frame = tk.Frame(self.frame, bg=Theme.COLORS['bg_secondary'])
        btn_frame.grid(row=0, column=2, sticky='e')

        self.min_btn = self._make_control(btn_frame, '─', self._on_minimize)
        self.max_btn = self._make_control(btn_frame, '☐', self._on_maximize)
        self.close_btn = self._make_control(btn_frame, '✕', lambda e: self._on_close(), hover_bg=Theme.COLORS['error'])

        # Drag bindings
        for widget in (self.frame, self.title_label):
            widget.bind('<Button-1>', self._wm.start_drag)
            widget.bind('<B1-Motion>', self._wm.on_drag)
            widget.bind('<Double-Button-1>', self._on_maximize)

    def _make_control(self, parent, text, command, hover_bg=None):
        """Create a window control button (minimize/maximize/close)."""
        normal_bg = Theme.COLORS['bg_secondary']
        hover = hover_bg or Theme.COLORS['bg_tertiary']
        btn = tk.Label(
            parent, text=text, width=4,
            bg=normal_bg, fg=Theme.COLORS['text'],
            font=('Segoe UI', 10),
        )
        btn.pack(side='left')
        btn.bind('<Enter>', lambda e: btn.config(bg=hover))
        btn.bind('<Leave>', lambda e: btn.config(bg=normal_bg))
        btn.bind('<Button-1>', command)
        return btn

    def _on_minimize(self, event=None):
        self._wm.minimize(event)

    def _on_maximize(self, event=None):
        maximized = self._wm.toggle_maximize(event)
        self.max_btn.config(text='❐' if maximized else '☐')
