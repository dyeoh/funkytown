"""
User-friendly GUI to interact with Auto Maple.

This module provides the main GUI window and manages:
- Window initialization with DPI awareness for 4K displays
- Tab navigation between View, Edit, and Settings pages
- Minimap display thread for real-time updates
- Layout auto-save functionality

The GUI uses a modern dark theme with proper scaling for high resolution displays.
"""

import time
import threading
import tkinter as tk
from tkinter import ttk
try:
    import tomllib
except ImportError:
    import tomli as tomllib
import pystray
from PIL import Image
from src.common import config, settings
from src.gui import Menu, View, Logs, Edit, Settings
from src.gui.theme import Theme


def get_version():
    """Read version from pyproject.toml."""
    try:
        with open('pyproject.toml', 'rb') as f:
            data = tomllib.load(f)
            return data.get('project', {}).get('version', '0.0.0')
    except Exception:
        return '0.0.0'


class GUI:
    """
    Main GUI controller for Auto Maple.
    
    This class manages the root Tkinter window and coordinates between
    the various GUI tabs (View, Edit, Settings). It handles:
    - Window sizing and DPI scaling for 4K displays
    - Tab navigation and dynamic window resizing
    - Background threads for minimap display and layout saving
    
    Attributes:
        DISPLAY_FRAME_RATE (int): Target FPS for minimap updates
        BASE_RESOLUTIONS (dict): Base window sizes before DPI scaling
        root (tk.Tk): The root Tkinter window
        menu (Menu): The menu bar
        navigation (ttk.Notebook): Tab container
        view (View): View tab for monitoring
        edit (Edit): Edit tab for routine editing
        settings (Settings): Settings tab for configuration
    """
    
    # Target frame rate for minimap display updates
    DISPLAY_FRAME_RATE = 30
    
    # Base window resolutions (designed for 1080p)
    BASE_RESOLUTIONS = {
        'DEFAULT': (800, 800),
        'Edit': (1400, 800)
    }

    def __init__(self):
        """
        Initialize the GUI with DPI awareness and dark theme.
        
        Sets up the root window, applies theming, creates all tabs,
        and configures the menu bar.
        """
        # Register this GUI instance globally
        config.gui = self

        # Create root window
        self.root = tk.Tk()
        
        # Remove default Windows title bar for custom theming
        self.root.overrideredirect(True)
        
        # Initialize theme system (applies dark styling)
        # This MUST be called before creating any widgets
        Theme.init(self.root)
        
        # Calculate window sizes based on screen resolution
        # This ensures the GUI fits properly on both 1080p and 4K displays
        self.RESOLUTIONS = self._calculate_resolutions()
        
        # Set window icon (for taskbar)
        try:
            icon = tk.PhotoImage(file='assets/icon.png')
            self.root.iconphoto(False, icon)
            self._icon = icon  # Keep reference
        except tk.TclError:
            self._icon = None
        
        # Allow resizing and set minimum size
        self.root.minsize(600, 600)
        
        # Configure root window grid for proper resizing
        # Row 0: Title bar, Row 1: Menu bar, Row 2: Content
        self.root.grid_rowconfigure(2, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        # Create custom title bar
        self._create_title_bar()
        
        # Build the custom themed menu bar (below title bar)
        self.menu = Menu(self.root)
        self.menu.grid(row=1, column=0, sticky='ew')

        # Initialize GUI variables
        self.routine_var = tk.StringVar()

        # Create main content frame
        self.content_frame = tk.Frame(self.root, bg=Theme.COLORS['bg'])
        self.content_frame.grid(row=2, column=0, sticky='nsew')
        self.content_frame.grid_rowconfigure(0, weight=1)
        self.content_frame.grid_columnconfigure(0, weight=1)

        # Create tab navigation container
        self.navigation = ttk.Notebook(self.content_frame)

        # Create individual tabs
        self.view = View(self.navigation)
        self.logs = Logs(self.navigation)
        self.edit = Edit(self.navigation)
        self.settings = Settings(self.navigation)

        # Pack navigation and bind tab change event
        self.navigation.pack(expand=True, fill='both')
        self.navigation.bind('<<NotebookTabChanged>>', self._resize_window)
        
        # Set initial window size and center on screen
        self.root.update_idletasks()
        self._set_geometry(self.RESOLUTIONS['DEFAULT'])
        self._center_window()
        
        # Set initial focus
        self.root.focus()
        
        # Bind resize handles
        self._setup_resize_handles()

        # Schedule device calibration popup after GUI is visible
        self.root.after(800, self._show_device_calibration)
    
    def _create_title_bar(self):
        """Create custom title bar with Gruvbox theme."""
        self.title_bar = tk.Frame(self.root, bg=Theme.COLORS['bg_secondary'], height=32)
        self.title_bar.grid(row=0, column=0, sticky='ew')
        self.title_bar.grid_columnconfigure(1, weight=1)
        
        # Icon (if available)
        if self._icon:
            try:
                # Resize icon for title bar
                small_icon = tk.PhotoImage(file='assets/icon.png').subsample(4, 4)
                self._small_icon = small_icon
                icon_label = tk.Label(self.title_bar, image=small_icon, 
                                      bg=Theme.COLORS['bg_secondary'])
                icon_label.grid(row=0, column=0, padx=(8, 4), pady=4)
            except:
                pass
        
        # Title label with version
        version = get_version()
        self.title_label = tk.Label(
            self.title_bar,
            text=f'funkytown {version}',
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['default']
        )
        self.title_label.grid(row=0, column=1, sticky='w', padx=4)
        
        # Window control buttons frame
        btn_frame = tk.Frame(self.title_bar, bg=Theme.COLORS['bg_secondary'])
        btn_frame.grid(row=0, column=2, sticky='e')
        
        # Minimize button
        self.min_btn = tk.Label(
            btn_frame, text='─', width=4,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=('Segoe UI', 10)
        )
        self.min_btn.pack(side='left')
        self.min_btn.bind('<Enter>', lambda e: self.min_btn.config(bg=Theme.COLORS['bg_tertiary']))
        self.min_btn.bind('<Leave>', lambda e: self.min_btn.config(bg=Theme.COLORS['bg_secondary']))
        self.min_btn.bind('<Button-1>', self._minimize)
        
        # Maximize button
        self.max_btn = tk.Label(
            btn_frame, text='☐', width=4,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=('Segoe UI', 10)
        )
        self.max_btn.pack(side='left')
        self.max_btn.bind('<Enter>', lambda e: self.max_btn.config(bg=Theme.COLORS['bg_tertiary']))
        self.max_btn.bind('<Leave>', lambda e: self.max_btn.config(bg=Theme.COLORS['bg_secondary']))
        self.max_btn.bind('<Button-1>', self._toggle_maximize)
        
        # Close button (quits the application)
        self.close_btn = tk.Label(
            btn_frame, text='✕', width=4,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            font=('Segoe UI', 10)
        )
        self.close_btn.pack(side='left')
        self.close_btn.bind('<Enter>', lambda e: self.close_btn.config(bg=Theme.COLORS['error']))
        self.close_btn.bind('<Leave>', lambda e: self.close_btn.config(bg=Theme.COLORS['bg_secondary']))
        self.close_btn.bind('<Button-1>', lambda e: self._quit_application())
        
        # Setup system tray icon
        self._setup_system_tray()
        
        # Make title bar draggable
        self.title_bar.bind('<Button-1>', self._start_drag)
        self.title_bar.bind('<B1-Motion>', self._on_drag)
        self.title_label.bind('<Button-1>', self._start_drag)
        self.title_label.bind('<B1-Motion>', self._on_drag)
        
        # Double-click to maximize
        self.title_bar.bind('<Double-Button-1>', self._toggle_maximize)
        self.title_label.bind('<Double-Button-1>', self._toggle_maximize)
        
        # Track window state
        self._maximized = False
        self._drag_start_x = 0
        self._drag_start_y = 0
        self._normal_geometry = None
    
    def _start_drag(self, event):
        """Start dragging the window."""
        self._drag_start_x = event.x_root - self.root.winfo_x()
        self._drag_start_y = event.y_root - self.root.winfo_y()
    
    def _on_drag(self, event):
        """Handle window dragging."""
        if self._maximized:
            # Restore window when dragging from maximized state
            self._toggle_maximize(None)
        x = event.x_root - self._drag_start_x
        y = event.y_root - self._drag_start_y
        self.root.geometry(f'+{x}+{y}')
    
    def _minimize(self, event):
        """Minimize window to taskbar."""
        # Need to temporarily show title bar for minimize to work
        self.root.overrideredirect(False)
        self.root.iconify()
        # Restore custom title bar when window is restored
        self.root.bind('<Map>', self._on_restore)
    
    def _on_restore(self, event):
        """Handle window restore from minimized state."""
        self.root.unbind('<Map>')
        self.root.overrideredirect(True)
    
    def _setup_system_tray(self):
        """Setup the system tray icon and menu."""
        # Create tray icon image
        try:
            self._tray_image = Image.open('assets/icon.png')
        except Exception:
            # Create a simple colored square if icon not found
            self._tray_image = Image.new('RGB', (64, 64), color='#fe8019')
        
        # Create tray menu
        menu = pystray.Menu(
            pystray.MenuItem('Show', self._show_from_tray, default=True),
            pystray.MenuItem('Quit', self._quit_from_tray)
        )
        
        # Create tray icon
        self._tray_icon = pystray.Icon(
            'funkytown',
            self._tray_image,
            'funkytown',
            menu
        )
        
        # Start tray icon in a separate thread
        tray_thread = threading.Thread(target=self._tray_icon.run, daemon=True)
        tray_thread.start()
    
    def _hide_to_tray(self):
        """Hide the window to system tray."""
        self.root.withdraw()
    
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
        self._tray_icon.stop()
        self.root.after(0, self._quit_application)
    
    def _quit_application(self):
        """Clean shutdown of the application."""
        # Restore stdout/stderr before quitting
        if hasattr(self, 'logs'):
            self.logs.restore_streams()
        # Stop the system tray icon
        if hasattr(self, '_tray_icon'):
            self._tray_icon.stop()
        # Clean up keyboard hooks and interception driver handles
        # to prevent orphaned system-wide hooks that block keyboard input
        _cleanup_system_hooks()
        # Destroy the window
        self.root.destroy()
    
    def _toggle_maximize(self, event):
        """Toggle between maximized and normal window state."""
        if self._maximized:
            # Restore to normal size
            if self._normal_geometry:
                self.root.geometry(self._normal_geometry)
            self.max_btn.config(text='☐')
            self._maximized = False
        else:
            # Maximize
            self._normal_geometry = self.root.geometry()
            screen_width = self.root.winfo_screenwidth()
            screen_height = self.root.winfo_screenheight()
            # Account for taskbar (approximately 40 pixels)
            self.root.geometry(f'{screen_width}x{screen_height-40}+0+0')
            self.max_btn.config(text='❐')
            self._maximized = True
    
    def _center_window(self):
        """Center the window on screen."""
        self.root.update_idletasks()
        width = self.root.winfo_width()
        height = self.root.winfo_height()
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        x = (screen_width - width) // 2
        y = (screen_height - height) // 2
        self.root.geometry(f'+{x}+{y}')
    
    def _set_geometry(self, geometry):
        """Set window geometry (size only, preserve position)."""
        self.root.geometry(geometry)
    
    def _setup_resize_handles(self):
        """Setup window resize handles on edges and corners."""
        # Create invisible resize grips
        grip_size = 8
        
        # Bottom-right corner grip (main resize handle)
        self.resize_grip = tk.Frame(self.root, bg=Theme.COLORS['bg_tertiary'], 
                                    width=grip_size, height=grip_size, cursor='size_nw_se')
        self.resize_grip.place(relx=1.0, rely=1.0, anchor='se')
        self.resize_grip.bind('<Button-1>', self._start_resize)
        self.resize_grip.bind('<B1-Motion>', self._on_resize)
        
        # Right edge
        self.resize_right = tk.Frame(self.root, width=4, cursor='size_we')
        self.resize_right.place(relx=1.0, y=32, relheight=1.0, height=-40, anchor='ne')
        self.resize_right.bind('<Button-1>', self._start_resize_right)
        self.resize_right.bind('<B1-Motion>', self._on_resize_right)
        
        # Bottom edge
        self.resize_bottom = tk.Frame(self.root, height=4, cursor='size_ns')
        self.resize_bottom.place(x=0, rely=1.0, relwidth=1.0, width=-8, anchor='sw')
        self.resize_bottom.bind('<Button-1>', self._start_resize_bottom)
        self.resize_bottom.bind('<B1-Motion>', self._on_resize_bottom)
        
        self._resize_start_width = 0
        self._resize_start_height = 0
        self._resize_start_x = 0
        self._resize_start_y = 0
    
    def _start_resize(self, event):
        """Start resizing from corner."""
        self._resize_start_width = self.root.winfo_width()
        self._resize_start_height = self.root.winfo_height()
        self._resize_start_x = event.x_root
        self._resize_start_y = event.y_root
    
    def _on_resize(self, event):
        """Handle corner resize."""
        delta_x = event.x_root - self._resize_start_x
        delta_y = event.y_root - self._resize_start_y
        new_width = max(600, self._resize_start_width + delta_x)
        new_height = max(600, self._resize_start_height + delta_y)
        self.root.geometry(f'{new_width}x{new_height}')
    
    def _start_resize_right(self, event):
        """Start resizing from right edge."""
        self._resize_start_width = self.root.winfo_width()
        self._resize_start_x = event.x_root
    
    def _on_resize_right(self, event):
        """Handle right edge resize."""
        delta_x = event.x_root - self._resize_start_x
        new_width = max(600, self._resize_start_width + delta_x)
        self.root.geometry(f'{new_width}x{self.root.winfo_height()}')
    
    def _start_resize_bottom(self, event):
        """Start resizing from bottom edge."""
        self._resize_start_height = self.root.winfo_height()
        self._resize_start_y = event.y_root
    
    def _on_resize_bottom(self, event):
        """Handle bottom edge resize."""
        delta_y = event.y_root - self._resize_start_y
        new_height = max(600, self._resize_start_height + delta_y)
        self.root.geometry(f'{self.root.winfo_width()}x{new_height}')

    def set_routine(self, arr):
        """
        Update the routine display variable.
        
        Args:
            arr: List of routine component names to display
        """
        self.routine_var.set(arr)

    def clear_routine_info(self):
        """
        Clear information in various GUI elements regarding the current routine.
        
        This clears details displays, status indicators, minimap overlays,
        and resets the editor. Note: Does not clear Listboxes containing
        routine Components, as that is handled by the Routine class.
        """
        self.view.details.clear_info()
        self.view.status.set_routine('')

        self.edit.minimap.redraw()
        self.edit.routine.commands.clear_contents()
        self.edit.routine.commands.update_display()
        self.edit.editor.reset()

    def _resize_window(self, e):
        """
        Callback to resize the window when a new tab is selected.
        
        Different tabs have different optimal sizes (e.g., Edit tab needs
        more horizontal space). This adjusts the window size accordingly
        while respecting the current window state (maximized/normal).
        
        Args:
            e: The Tkinter event object containing the tab widget
        """
        nav = e.widget
        curr_id = nav.select()
        nav.nametowidget(curr_id).focus()  # Focus the current Tab
        page = nav.tab(curr_id, 'text')
        
        # Only resize if window is not maximized
        if self.root.state() != 'zoomed':
            # Get the target resolution
            if page in self.RESOLUTIONS:
                target = self.RESOLUTIONS[page]
            else:
                target = self.RESOLUTIONS['DEFAULT']
            
            self.root.geometry(target)
    
    def _calculate_resolutions(self):
        """
        Calculate window sizes based on screen resolution.
        
        On high resolution displays (4K), the base sizes are scaled up
        proportionally so the GUI takes up a similar percentage of
        screen space as it would on 1080p.
        
        Returns:
            dict: Resolution strings for each window mode
        """
        # Get screen dimensions
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        
        # Reference resolution (1080p) - base sizes are designed for this
        ref_width = 1920
        ref_height = 1080
        
        # Calculate scale factor based on screen height
        # This keeps the GUI proportionally sized on any resolution
        scale = screen_height / ref_height
        
        # Apply scale to base resolutions
        resolutions = {}
        for name, (width, height) in self.BASE_RESOLUTIONS.items():
            scaled_width = int(width * scale)
            scaled_height = int(height * scale)
            
            # Ensure window doesn't exceed screen size (leave some margin)
            max_width = int(screen_width * 0.9)
            max_height = int(screen_height * 0.9)
            scaled_width = min(scaled_width, max_width)
            scaled_height = min(scaled_height, max_height)
            
            resolutions[name] = f"{scaled_width}x{scaled_height}"
        
        return resolutions

    def _show_device_calibration(self):
        """Show device calibration popup on startup if not frozen."""
        from src.gui.settings.devices import show_startup_calibration
        show_startup_calibration(self.root, on_complete=self._on_calibration_complete)

    def _on_calibration_complete(self):
        """Refresh device settings panel after calibration."""
        if hasattr(self, 'settings') and hasattr(self.settings, 'devices'):
            self.settings.devices.refresh()

    def start(self):
        """
        Start the GUI and all background threads.
        
        Launches the minimap display thread and layout auto-save thread,
        then enters the Tkinter main event loop. This method blocks until
        the window is closed.
        """
        # Start minimap display update thread
        display_thread = threading.Thread(target=self._display_minimap)
        display_thread.daemon = True  # Thread will exit when main program exits
        display_thread.start()

        # Start layout auto-save thread
        layout_thread = threading.Thread(target=self._save_layout)
        layout_thread.daemon = True
        layout_thread.start()

        # Enter main event loop (blocks until window is closed)
        self.root.mainloop()

    def _display_minimap(self):
        """
        Background thread function to update the minimap display.
        
        Runs continuously at the configured frame rate, updating the
        minimap canvas with the current game state.
        """
        delay = 1 / self.DISPLAY_FRAME_RATE
        while True:
            self.view.minimap.display_minimap()
            time.sleep(delay)

    def _save_layout(self):
        """
        Background thread function to periodically save the layout.
        
        Saves the current Layout object every 5 seconds.
        """
        while True:
            if config.layout is not None:
                config.layout.save()
            time.sleep(5)


def _cleanup_system_hooks():
    """Clean up system-wide keyboard hooks and interception driver handles.
    
    The `keyboard` library installs a WH_KEYBOARD_LL hook that can persist
    after process exit due to a bug in its atexit handler (passes the callback
    function instead of the hook handle to UnhookWindowsHookEx). The interception
    driver opens kernel handles to all device slots that should be explicitly closed.
    
    If these are not cleaned up, keyboard input can be blocked system-wide
    until the PC is rebooted.
    """
    try:
        import keyboard
        keyboard.unhook_all()
    except Exception:
        pass
    
    try:
        import interception
        if hasattr(interception, 'inputs') and hasattr(interception.inputs, 'interception'):
            interception.inputs.interception._destroy_context()
    except Exception:
        pass


if __name__ == '__main__':
    # Entry point for running the GUI standalone
    gui = GUI()
    gui.start()
