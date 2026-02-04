"""
Gruvbox Dark Theme Configuration for Auto Maple GUI.

This module provides a centralized theming system with:
- Gruvbox color palette (warm, retro dark theme)
- High DPI / 4K display support with automatic scaling
- Consistent styling across all GUI components
- Themed scrollbars, menus, and window elements
- Helper functions for applying themes to tkinter and ttk widgets

Gruvbox is a retro groove color scheme designed to be warm and
easy on the eyes while maintaining good contrast and readability.

Usage:
    from src.gui.theme import Theme
    
    # Initialize theme with root window (call once at startup)
    Theme.init(root)
    
    # Apply theme to individual widgets
    Theme.apply_to_frame(frame)
    Theme.apply_to_button(button)
    
    # Get colors directly
    bg_color = Theme.COLORS['bg']
"""

import tkinter as tk
from tkinter import ttk
import ctypes
import platform


class Theme:
    """
    Centralized Gruvbox theme configuration for the GUI.
    
    Provides the Gruvbox dark color scheme - a retro groove palette
    that's warm and easy on the eyes. Supports high DPI displays
    through automatic scaling detection.
    
    Gruvbox Colors:
        - Warm backgrounds: dark0, dark1, dark2, dark3
        - Bright accents: orange, yellow, green, aqua
        - Neutral text: light1, light2, light3
    
    Attributes:
        COLORS (dict): Gruvbox color palette
        FONTS (dict): Font configurations scaled for DPI
        PADDING (dict): Consistent padding/margin values
        SCALE (float): DPI scaling factor (1.0 = 96 DPI)
    """
    
    # =========================================================================
    # COLOR PALETTE - Gruvbox Dark Theme
    # https://github.com/morhetz/gruvbox
    # =========================================================================
    COLORS = {
        # Gruvbox backgrounds (dark0 -> dark4)
        'bg': '#282828',              # dark0 - Main window background
        'bg_secondary': '#3c3836',     # dark1 - Secondary panels/frames
        'bg_tertiary': '#504945',      # dark2 - Accent backgrounds, hover states
        'bg_input': '#32302f',         # dark0_soft - Input field backgrounds
        
        # Gruvbox accent colors (bright)
        'accent': '#fe8019',           # bright_orange - Primary accent
        'accent_hover': '#fabd2f',     # bright_yellow - Hover state
        'accent_secondary': '#d3869b', # bright_purple - Secondary accent
        
        # Gruvbox text colors (light)
        'text': '#ebdbb2',             # light1 - Primary text
        'text_secondary': '#a89984',   # gray - Secondary/muted text
        'text_disabled': '#665c54',    # dark4 - Disabled text
        'text_accent': '#fe8019',      # bright_orange - Accent text
        
        # Gruvbox borders
        'border': '#504945',           # dark2 - Default border
        'border_focus': '#fe8019',     # bright_orange - Focused border
        'border_light': '#665c54',     # dark4 - Lighter border for depth
        
        # Gruvbox status colors
        'success': '#b8bb26',          # bright_green - Success/enabled
        'warning': '#fabd2f',          # bright_yellow - Warning state
        'error': '#fb4934',            # bright_red - Error/danger state
        'info': '#83a598',             # bright_blue - Informational
        
        # Canvas/minimap specific (Gruvbox-inspired)
        'canvas_bg': '#1d2021',        # dark0_hard - Dark canvas background
        'path_line': '#8ec07c',        # bright_aqua - Aqua path lines
        'player_marker': '#fb4934',    # bright_red - Red player position
        'point_enabled': '#b8bb26',    # bright_green - Green enabled points
        'point_disabled': '#fb4934',   # bright_red - Red disabled points
        'rune_marker': '#d3869b',      # bright_purple - Purple rune marker
        
        # Additional Gruvbox colors for theming
        'scrollbar_bg': '#504945',     # dark2 - Scrollbar background
        'scrollbar_thumb': '#7c6f64',  # gray_245 - Scrollbar thumb
        'scrollbar_hover': '#fe8019',  # bright_orange - Scrollbar hover
        'menu_bg': '#3c3836',          # dark1 - Menu background
        'menu_hover': '#504945',       # dark2 - Menu hover
    }
    
    # =========================================================================
    # SCALING - DPI Awareness
    # =========================================================================
    SCALE = 1.0  # Will be calculated based on system DPI
    BASE_DPI = 96  # Standard DPI baseline
    
    # =========================================================================
    # FONTS - Scaled based on DPI
    # =========================================================================
    FONTS = {
        'default': ('Segoe UI', 10),
        'heading': ('Segoe UI', 12, 'bold'),
        'subheading': ('Segoe UI', 11),
        'small': ('Segoe UI', 9),
        'monospace': ('Consolas', 10),
        'button': ('Segoe UI', 10),
    }
    
    # =========================================================================
    # SPACING - Consistent padding/margins (scaled)
    # =========================================================================
    PADDING = {
        'tiny': 2,
        'small': 5,
        'medium': 10,
        'large': 15,
        'xlarge': 20,
    }
    
    # =========================================================================
    # WIDGET DIMENSIONS - Base sizes (will be scaled)
    # =========================================================================
    DIMENSIONS = {
        'button_width': 10,
        'entry_width': 20,
        'listbox_width': 25,
        'listbox_height': 15,
        'canvas_minimap_width': 400,
        'canvas_minimap_height': 300,
        'scrollbar_width': 12,
    }
    
    # =========================================================================
    # INITIALIZATION
    # =========================================================================
    @classmethod
    def init(cls, root: tk.Tk) -> None:
        """
        Initialize the theme system and apply to the root window.
        
        This method should be called once at application startup, before
        creating any widgets. It:
        - Enables dark mode title bar on Windows
        - Calculates the scaling factor
        - Configures ttk styles
        - Applies theme to root window
        
        Args:
            root: The root Tk window instance
        """
        cls._enable_dpi_awareness()
        cls._calculate_scale(root)
        cls._scale_fonts()
        cls._scale_padding()
        cls._configure_ttk_styles(root)
        cls._apply_to_root(root)
    
    @classmethod
    def _enable_dpi_awareness(cls) -> None:
        """
        DPI awareness configuration.
        
        We intentionally do NOT enable DPI awareness here. This lets Windows
        handle all scaling automatically, which makes the GUI look the same
        on 4K displays as it does on 1080p - Windows will scale the entire
        app appropriately.
        
        If we enabled DPI awareness, Tkinter would render at native resolution
        which often causes elements to appear too large or require manual
        scaling that's difficult to get right across all display configurations.
        """
        # Intentionally not calling any DPI awareness APIs
        # This lets Windows scale the entire app uniformly
        pass
    
    @classmethod
    def _calculate_scale(cls, root: tk.Tk) -> None:
        """
        Calculate the DPI scaling factor.
        
        Since we're letting Windows handle DPI scaling, we keep our
        internal scale at 1.0. All manual scaling is disabled.
        
        Args:
            root: The root Tk window instance
        """
        # Keep scale at 1.0 - Windows handles DPI scaling for us
        cls.SCALE = 1.0
    
    @classmethod
    def _scale_fonts(cls) -> None:
        """
        Scale font sizes based on DPI.
        
        Since SCALE is already dampened in _calculate_scale, we use it
        directly for font scaling.
        """
        scaled_fonts = {}
        for name, font_tuple in cls.FONTS.items():
            if len(font_tuple) == 2:
                family, size = font_tuple
                scaled_fonts[name] = (family, int(size * cls.SCALE))
            else:
                family, size, style = font_tuple
                scaled_fonts[name] = (family, int(size * cls.SCALE), style)
        cls.FONTS = scaled_fonts
    
    @classmethod
    def _scale_padding(cls) -> None:
        """Scale all padding values based on DPI."""
        cls.PADDING = {k: int(v * cls.SCALE) for k, v in cls.PADDING.items()}
        cls.DIMENSIONS = {k: int(v * cls.SCALE) for k, v in cls.DIMENSIONS.items()}
    
    @classmethod
    def _configure_ttk_styles(cls, root: tk.Tk) -> None:
        """
        Configure ttk widget styles for the dark theme.
        
        Args:
            root: The root Tk window instance
        """
        style = ttk.Style(root)
        
        # Use 'clam' theme as base - it's most customizable
        style.theme_use('clam')
        
        # ----- Notebook (Tab Container) -----
        style.configure('TNotebook',
            background=cls.COLORS['bg'],
            borderwidth=0,
        )
        style.configure('TNotebook.Tab',
            background=cls.COLORS['bg_secondary'],
            foreground=cls.COLORS['text'],
            padding=[cls.PADDING['medium'], cls.PADDING['small']],
            font=cls.FONTS['default'],
        )
        style.map('TNotebook.Tab',
            background=[
                ('selected', cls.COLORS['bg_tertiary']),
                ('active', cls.COLORS['border']),
            ],
            foreground=[
                ('selected', cls.COLORS['text']),
                ('active', cls.COLORS['text']),
            ],
        )
        
        # ----- LabelFrame -----
        style.configure('TLabelframe',
            background=cls.COLORS['bg_secondary'],
            bordercolor=cls.COLORS['border'],
            relief='solid',
            borderwidth=1,
        )
        style.configure('TLabelframe.Label',
            background=cls.COLORS['bg_secondary'],
            foreground=cls.COLORS['accent'],
            font=cls.FONTS['subheading'],
        )
        
        # ----- Frame -----
        style.configure('TFrame',
            background=cls.COLORS['bg'],
        )
        
        # ----- Button -----
        style.configure('TButton',
            background=cls.COLORS['accent'],
            foreground=cls.COLORS['text'],
            borderwidth=0,
            focuscolor=cls.COLORS['accent'],
            padding=[cls.PADDING['medium'], cls.PADDING['small']],
            font=cls.FONTS['button'],
        )
        style.map('TButton',
            background=[
                ('active', cls.COLORS['accent_hover']),
                ('disabled', cls.COLORS['border']),
            ],
            foreground=[
                ('disabled', cls.COLORS['text_disabled']),
            ],
        )
        
        # Secondary button style
        style.configure('Secondary.TButton',
            background=cls.COLORS['bg_tertiary'],
            foreground=cls.COLORS['text'],
        )
        style.map('Secondary.TButton',
            background=[
                ('active', cls.COLORS['border']),
            ],
        )
        
        # ----- Label -----
        style.configure('TLabel',
            background=cls.COLORS['bg_secondary'],
            foreground=cls.COLORS['text'],
            font=cls.FONTS['default'],
        )
        
        # ----- Entry -----
        style.configure('TEntry',
            fieldbackground=cls.COLORS['bg_input'],
            foreground=cls.COLORS['text'],
            bordercolor=cls.COLORS['border'],
            insertcolor=cls.COLORS['text'],
            font=cls.FONTS['default'],
        )
        style.map('TEntry',
            bordercolor=[
                ('focus', cls.COLORS['border_focus']),
            ],
        )
        
        # ----- Checkbutton -----
        style.configure('TCheckbutton',
            background=cls.COLORS['bg_secondary'],
            foreground=cls.COLORS['text'],
            font=cls.FONTS['default'],
        )
        style.map('TCheckbutton',
            background=[
                ('active', cls.COLORS['bg_secondary']),
            ],
        )
        
        # ----- Radiobutton -----
        style.configure('TRadiobutton',
            background=cls.COLORS['bg_secondary'],
            foreground=cls.COLORS['text'],
            font=cls.FONTS['default'],
        )
        style.map('TRadiobutton',
            background=[
                ('active', cls.COLORS['bg_secondary']),
            ],
        )
        
        # ----- Scrollbar -----
        style.configure('TScrollbar',
            background=cls.COLORS['scrollbar_thumb'],
            troughcolor=cls.COLORS['scrollbar_bg'],
            borderwidth=0,
            arrowsize=cls.DIMENSIONS['scrollbar_width'],
        )
        style.map('TScrollbar',
            background=[
                ('active', cls.COLORS['scrollbar_hover']),
                ('pressed', cls.COLORS['accent']),
            ],
        )
        
        # Vertical scrollbar
        style.configure('Vertical.TScrollbar',
            background=cls.COLORS['scrollbar_thumb'],
            troughcolor=cls.COLORS['scrollbar_bg'],
        )
        
        # Horizontal scrollbar
        style.configure('Horizontal.TScrollbar',
            background=cls.COLORS['scrollbar_thumb'],
            troughcolor=cls.COLORS['scrollbar_bg'],
        )
        
        # ----- Combobox -----
        style.configure('TCombobox',
            fieldbackground=cls.COLORS['bg_input'],
            background=cls.COLORS['bg_tertiary'],
            foreground=cls.COLORS['text'],
            arrowcolor=cls.COLORS['text'],
            bordercolor=cls.COLORS['border'],
        )
    
    @classmethod
    def _apply_to_root(cls, root: tk.Tk) -> None:
        """
        Apply theme to the root window.
        
        Args:
            root: The root Tk window instance
        """
        root.configure(bg=cls.COLORS['bg'])
        # Set default font for the application
        root.option_add('*Font', cls.FONTS['default'])
        root.option_add('*Background', cls.COLORS['bg'])
        root.option_add('*Foreground', cls.COLORS['text'])
    
    # =========================================================================
    # WIDGET STYLING HELPERS
    # =========================================================================
    @classmethod
    def apply_to_frame(cls, widget: tk.Frame) -> None:
        """Apply theme styling to a tk.Frame widget."""
        widget.configure(
            bg=cls.COLORS['bg_secondary'],
            highlightbackground=cls.COLORS['border'],
            highlightthickness=0,
        )
    
    @classmethod
    def apply_to_labelframe(cls, widget: tk.LabelFrame) -> None:
        """Apply theme styling to a tk.LabelFrame widget."""
        widget.configure(
            bg=cls.COLORS['bg_secondary'],
            fg=cls.COLORS['accent'],
            font=cls.FONTS['subheading'],
            bd=1,
            relief='solid',
            highlightbackground=cls.COLORS['border'],
        )
    
    @classmethod
    def apply_to_label(cls, widget: tk.Label, secondary: bool = False) -> None:
        """Apply theme styling to a tk.Label widget."""
        widget.configure(
            bg=cls.COLORS['bg_secondary'],
            fg=cls.COLORS['text_secondary'] if secondary else cls.COLORS['text'],
            font=cls.FONTS['default'],
        )
    
    @classmethod
    def apply_to_button(cls, widget: tk.Button, secondary: bool = False) -> None:
        """Apply theme styling to a tk.Button widget."""
        if secondary:
            widget.configure(
                bg=cls.COLORS['bg_tertiary'],
                fg=cls.COLORS['text'],
                activebackground=cls.COLORS['border'],
                activeforeground=cls.COLORS['text'],
                font=cls.FONTS['button'],
                bd=0,
                cursor='hand2',
                padx=cls.PADDING['medium'],
                pady=cls.PADDING['small'],
            )
        else:
            widget.configure(
                bg=cls.COLORS['accent'],
                fg=cls.COLORS['text'],
                activebackground=cls.COLORS['accent_hover'],
                activeforeground=cls.COLORS['text'],
                font=cls.FONTS['button'],
                bd=0,
                cursor='hand2',
                padx=cls.PADDING['medium'],
                pady=cls.PADDING['small'],
            )
    
    @classmethod
    def apply_to_entry(cls, widget: tk.Entry, disabled: bool = False) -> None:
        """Apply theme styling to a tk.Entry widget."""
        widget.configure(
            bg=cls.COLORS['bg_input'],
            fg=cls.COLORS['text'] if not disabled else cls.COLORS['text_disabled'],
            insertbackground=cls.COLORS['text'],
            selectbackground=cls.COLORS['accent'],
            selectforeground=cls.COLORS['text'],
            font=cls.FONTS['default'],
            bd=1,
            relief='solid',
            highlightthickness=1,
            highlightbackground=cls.COLORS['border'],
            highlightcolor=cls.COLORS['border_focus'],
            disabledbackground=cls.COLORS['bg_secondary'],
            disabledforeground=cls.COLORS['text_disabled'],
        )
    
    @classmethod
    def apply_to_listbox(cls, widget: tk.Listbox) -> None:
        """Apply theme styling to a tk.Listbox widget."""
        widget.configure(
            bg=cls.COLORS['bg_input'],
            fg=cls.COLORS['text'],
            selectbackground=cls.COLORS['accent'],
            selectforeground=cls.COLORS['text'],
            font=cls.FONTS['default'],
            bd=1,
            relief='solid',
            highlightthickness=1,
            highlightbackground=cls.COLORS['border'],
            highlightcolor=cls.COLORS['border_focus'],
        )
    
    @classmethod
    def apply_to_text(cls, widget: tk.Text) -> None:
        """Apply theme styling to a tk.Text widget."""
        widget.configure(
            bg=cls.COLORS['bg_input'],
            fg=cls.COLORS['text'],
            insertbackground=cls.COLORS['text'],
            selectbackground=cls.COLORS['accent'],
            selectforeground=cls.COLORS['text'],
            font=cls.FONTS['default'],
            bd=1,
            relief='solid',
            highlightthickness=1,
            highlightbackground=cls.COLORS['border'],
            highlightcolor=cls.COLORS['border_focus'],
        )
    
    @classmethod
    def apply_to_canvas(cls, widget: tk.Canvas) -> None:
        """Apply theme styling to a tk.Canvas widget."""
        widget.configure(
            bg=cls.COLORS['canvas_bg'],
            highlightthickness=0,
            bd=0,
        )
    
    @classmethod
    def apply_to_scrollbar(cls, widget: tk.Scrollbar) -> None:
        """Apply Gruvbox theme styling to a tk.Scrollbar widget."""
        widget.configure(
            bg=cls.COLORS['scrollbar_thumb'],
            troughcolor=cls.COLORS['scrollbar_bg'],
            activebackground=cls.COLORS['scrollbar_hover'],
            highlightthickness=0,
            bd=0,
            width=cls.DIMENSIONS.get('scrollbar_width', 12),
        )
    
    @classmethod
    def apply_to_checkbutton(cls, widget: tk.Checkbutton) -> None:
        """Apply theme styling to a tk.Checkbutton widget."""
        widget.configure(
            bg=cls.COLORS['bg_secondary'],
            fg=cls.COLORS['text'],
            activebackground=cls.COLORS['bg_secondary'],
            activeforeground=cls.COLORS['text'],
            selectcolor=cls.COLORS['bg_input'],
            font=cls.FONTS['default'],
            bd=0,
            highlightthickness=0,
        )
    
    @classmethod
    def apply_to_radiobutton(cls, widget: tk.Radiobutton) -> None:
        """Apply theme styling to a tk.Radiobutton widget."""
        widget.configure(
            bg=cls.COLORS['bg_secondary'],
            fg=cls.COLORS['text'],
            activebackground=cls.COLORS['bg_secondary'],
            activeforeground=cls.COLORS['text'],
            selectcolor=cls.COLORS['bg_input'],
            font=cls.FONTS['default'],
            bd=0,
            highlightthickness=0,
        )
    
    @classmethod
    def apply_to_menu(cls, widget: tk.Menu) -> None:
        """Apply Gruvbox theme styling to a tk.Menu widget."""
        widget.configure(
            bg=cls.COLORS['menu_bg'],
            fg=cls.COLORS['text'],
            activebackground=cls.COLORS['accent'],
            activeforeground=cls.COLORS['text'],
            selectcolor=cls.COLORS['accent'],
            font=cls.FONTS['default'],
            bd=0,
            relief='flat',
        )
    
    # =========================================================================
    # UTILITY METHODS
    # =========================================================================
    @classmethod
    def get_scaled_size(cls, width: int, height: int) -> tuple:
        """
        Get DPI-scaled dimensions.
        
        Args:
            width: Base width in pixels
            height: Base height in pixels
            
        Returns:
            Tuple of (scaled_width, scaled_height)
        """
        return (int(width * cls.SCALE), int(height * cls.SCALE))
    
    @classmethod
    def get_scaled_geometry(cls, width: int, height: int) -> str:
        """
        Get DPI-scaled geometry string for window sizing.
        
        Args:
            width: Base width in pixels
            height: Base height in pixels
            
        Returns:
            Geometry string like "1600x1200"
        """
        scaled_w, scaled_h = cls.get_scaled_size(width, height)
        return f"{scaled_w}x{scaled_h}"
