"""
Edit Minimap Component.

Displays the minimap sample with Point markers for the routine editor.
Unlike the View minimap, this shows a static sample with editing overlays.
"""

import tkinter as tk

import cv2
import numpy as np
from PIL import Image, ImageTk

from src.common import config, utils
from src.gui.interfaces import LabelFrame
from src.gui.theme import Theme
from src.routine.components import Point


class Minimap(LabelFrame):
    """
    Minimap display for the Edit tab.

    Shows a static minimap sample with Point location markers.
    Used for visualizing where Points are located when editing.

    Args:
        parent: Parent widget
        **kwargs: Additional arguments passed to LabelFrame
    """

    # Base dimensions (scaled for DPI)
    BASE_WIDTH = 400
    BASE_HEIGHT = 300

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Minimap', **kwargs)

        # Calculate scaled dimensions (also the max footprint budget for
        # aspect-fit canvas resizing — see resize_to_fit())
        self.MAX_WIDTH = int(self.BASE_WIDTH * Theme.SCALE)
        self.MAX_HEIGHT = int(self.BASE_HEIGHT * Theme.SCALE)
        self.WIDTH = self.MAX_WIDTH
        self.HEIGHT = self.MAX_HEIGHT

        # Create canvas with dark theme
        self.canvas = tk.Canvas(
            self,
            width=self.WIDTH,
            height=self.HEIGHT,
            borderwidth=0,
            highlightthickness=0
        )
        Theme.apply_to_canvas(self.canvas)
        self.canvas.pack(padx=Theme.PADDING['small'], pady=Theme.PADDING['small'])
        self.container = None

        self.draw_default()

    def _get_resized_minimap(self):
        """Return the minimap sample as a resized RGB image, or None if unavailable."""
        sample = config.capture.minimap_sample
        if sample is None or not isinstance(sample, np.ndarray) or sample.size == 0:
            return None
        try:
            rgb = cv2.cvtColor(sample, cv2.COLOR_BGR2RGB)
        except cv2.error:
            return None
        return self.resize_to_fit(rgb)

    def draw_point(self, location):
        """Draws a circle representing a Point centered at LOCATION."""
        img = self._get_resized_minimap()
        if img is None:
            return
        utils.draw_location(img, location, (0, 255, 0))
        self.draw(img)

    def draw_default(self):
        """Displays just the minimap sample without any markings."""
        img = self._get_resized_minimap()
        if img is None:
            return
        self.draw(img)

    def redraw(self):
        """Re-draws the current point if it exists, otherwise resets to the default state."""

        selects = self.parent.routine.components.listbox.curselection()
        if len(selects) > 0:
            index = int(selects[0])
            obj = config.routine[index]
            if isinstance(obj, Point):
                self.draw_point(obj.location)
                self.parent.record.clear_selection()
            else:
                self.draw_default()
        else:
            self.draw_default()

    def resize_to_fit(self, img):
        """Resizes the Canvas to IMG's aspect ratio (within the max
        footprint) so it fills the panel with no letterboxing, then
        returns a copy of IMG resized to that exact Canvas size."""

        height, width, _ = img.shape
        capture_ratio = width / height
        self.WIDTH, self.HEIGHT = utils.fit_aspect_ratio(
            capture_ratio, self.MAX_WIDTH, self.MAX_HEIGHT)
        self.canvas.config(width=self.WIDTH, height=self.HEIGHT)
        if self.container is not None:
            self.canvas.coords(self.container, self.WIDTH // 2, self.HEIGHT // 2)

        if self.WIDTH > 0 and self.HEIGHT > 0:
            img = cv2.resize(img, (self.WIDTH, self.HEIGHT), interpolation=cv2.INTER_AREA)
        return img

    def draw(self, img):
        """Draws IMG onto the Canvas."""

        if config.layout:
            config.layout.draw(img)     # Display the current Layout

        img = ImageTk.PhotoImage(Image.fromarray(img))
        if self.container is None:
            self.container = self.canvas.create_image(self.WIDTH // 2,
                                                      self.HEIGHT // 2,
                                                      image=img, anchor=tk.CENTER)
        else:
            self.canvas.itemconfig(self.container, image=img)
        self._img = img                 # Prevent garbage collection
