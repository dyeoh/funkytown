"""
Minimap Display Component.

Provides a real-time visualization of the game minimap with overlays for:
- Player position (red circle)
- Rune position (purple circle when active)
- Routine points (green when enabled, red when disabled)
- Path lines showing current movement route (cyan)
- Layout information

The canvas scales based on the current DPI settings.
"""

import tkinter as tk

import cv2
import numpy as np
from PIL import Image, ImageTk

from src.common import config, utils
from src.common.bot_state import BotState
from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme
from src.routine.components import Point


class Minimap(LabelFrame):
    """
    A panel displaying the real-time game minimap with bot overlays.

    The minimap is rendered to a Canvas widget and updated at the
    configured frame rate. Various overlays show bot state:
    - Player position
    - Active rune location
    - Routine waypoints
    - Custom layout markings

    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame

    Attributes:
        MAX_WIDTH (int): Max canvas width in pixels (scaled for DPI)
        MAX_HEIGHT (int): Max canvas height in pixels (scaled for DPI)
        WIDTH (int): Current canvas width, aspect-fit to the captured
            minimap within MAX_WIDTH/MAX_HEIGHT
        HEIGHT (int): Current canvas height, aspect-fit to the captured
            minimap within MAX_WIDTH/MAX_HEIGHT
        canvas (tk.Canvas): The drawing surface
        container: Canvas image container ID
    """

    # Base dimensions (will be scaled for DPI)
    BASE_WIDTH = 400
    BASE_HEIGHT = 300

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Minimap', **kwargs)

        # Calculate scaled dimensions (also the max footprint budget for
        # aspect-fit canvas resizing — see display_minimap())
        self.MAX_WIDTH = Theme.DIMENSIONS.get('canvas_minimap_width',
                                              int(self.BASE_WIDTH * Theme.SCALE))
        self.MAX_HEIGHT = Theme.DIMENSIONS.get('canvas_minimap_height',
                                               int(self.BASE_HEIGHT * Theme.SCALE))
        self.WIDTH = self.MAX_WIDTH
        self.HEIGHT = self.MAX_HEIGHT
        self._last_capture_ratio = None

        # Create canvas for minimap display
        self.canvas = tk.Canvas(
            self,
            width=self.WIDTH,
            height=self.HEIGHT,
            borderwidth=0,
            highlightthickness=0
        )
        Theme.apply_to_canvas(self.canvas)
        self.canvas.pack(padx=Theme.PADDING['small'], pady=Theme.PADDING['small'])

        # Image container (created on first display)
        self.container = None

    def display_minimap(self):
        """
        Update the minimap display with current game state.

        This method is called repeatedly by the display thread to render:
        1. The base minimap image from screen capture
        2. Rune position marker (if active)
        3. Routine point markers
        4. Layout overlays
        5. Player position marker

        The canvas is resized to match the captured minimap's aspect ratio
        (within a max footprint) so the image fills the panel without
        letterboxing; the image is then resized to that exact canvas size.
        """
        minimap = config.capture.minimap
        if not minimap:
            return

        # Validate minimap image before conversion
        minimap_img = minimap.get('minimap')
        if minimap_img is None or not isinstance(minimap_img, np.ndarray) or minimap_img.size == 0:
            return

        # Extract minimap data
        rune_active = minimap['rune_active']
        rune_pos = minimap['rune_pos']
        player_pos = minimap['player_pos']

        # Convert BGR to RGB for display
        try:
            img = cv2.cvtColor(minimap_img, cv2.COLOR_BGR2RGB)
        except cv2.error:
            return
        height, width, _ = img.shape

        # Resize the canvas itself to match the captured minimap's aspect
        # ratio (within the DPI-scaled max footprint) so the image fills
        # the panel with no letterboxing. Only reconfigure the canvas when
        # the ratio actually changes (e.g. on map change) to avoid
        # per-frame layout jank.
        capture_ratio = width / height
        if (self._last_capture_ratio is None
                or abs(capture_ratio - self._last_capture_ratio) > 0.01):
            self._last_capture_ratio = capture_ratio
            self.WIDTH, self.HEIGHT = utils.fit_aspect_ratio(
                capture_ratio, self.MAX_WIDTH, self.MAX_HEIGHT)
            self.canvas.config(width=self.WIDTH, height=self.HEIGHT)
            if self.container is not None:
                self.canvas.coords(self.container, self.WIDTH // 2, self.HEIGHT // 2)

        if self.WIDTH > 0 and self.HEIGHT > 0:
            img = cv2.resize(img, (self.WIDTH, self.HEIGHT),
                           interpolation=cv2.INTER_AREA)

        # Draw rune position marker (purple circle)
        if rune_active:
            cv2.circle(
                img,
                utils.convert_to_absolute(rune_pos, img),
                3,
                (128, 0, 128),  # Purple
                -1  # Filled
            )

        # Draw routine points (green when enabled, red when disabled)
        point_color = ((0, 255, 0) if config.state_manager.state == BotState.ENABLED
                      else (255, 0, 0))
        for p in config.routine.sequence:
            if isinstance(p, Point):
                utils.draw_location(img, p.location, point_color)

        # Draw custom layout overlays
        if config.layout:
            config.layout.draw(img)

        # Draw player position (red circle) on top of everything
        cv2.circle(
            img,
            utils.convert_to_absolute(player_pos, img),
            3,
            (0, 0, 255),  # Red
            -1  # Filled
        )

        # Convert to PhotoImage and display on canvas
        img = ImageTk.PhotoImage(Image.fromarray(img))

        if self.container is None:
            # Create image container on first render
            self.container = self.canvas.create_image(
                self.WIDTH // 2,
                self.HEIGHT // 2,
                image=img,
                anchor=tk.CENTER
            )
        else:
            # Update existing container
            self.canvas.itemconfig(self.container, image=img)

        # Keep reference to prevent garbage collection
        self._img = img
