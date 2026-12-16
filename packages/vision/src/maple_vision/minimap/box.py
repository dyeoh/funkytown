"""A rectangle in client-area pixels (ADR-0004)."""

from __future__ import annotations

from dataclasses import dataclass

from ..frames import Image

Corners = tuple[tuple[int, int], tuple[int, int]]  # ((left, top), (right, bottom)), as the map cache stores a box


@dataclass(frozen=True, slots=True)
class Box:
    """A rectangle: ``left`` and ``top`` are inside it, ``right`` and ``bottom`` are just outside."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        """Pixels across."""
        return self.right - self.left

    @property
    def height(self) -> int:
        """Pixels down."""
        return self.bottom - self.top

    @property
    def area(self) -> int:
        """Pixels inside; 0 for a box with no inside."""
        return max(0, self.width) * max(0, self.height)

    @property
    def empty(self) -> bool:
        """True if the box has no inside."""
        return self.width <= 0 or self.height <= 0

    @property
    def corners(self) -> Corners:
        """``((left, top), (right, bottom))``."""
        return (self.left, self.top), (self.right, self.bottom)

    @classmethod
    def from_corners(cls, top_left: tuple[int, int], bottom_right: tuple[int, int]) -> Box:
        """The box between two corners."""
        return cls(int(top_left[0]), int(top_left[1]), int(bottom_right[0]), int(bottom_right[1]))

    def same_as(self, other: Box | None, tolerance_px: int) -> bool:
        """True if every side is within ``tolerance_px`` of ``other``'s."""
        if other is None:
            return False
        return (
            abs(self.left - other.left) <= tolerance_px
            and abs(self.top - other.top) <= tolerance_px
            and abs(self.right - other.right) <= tolerance_px
            and abs(self.bottom - other.bottom) <= tolerance_px
        )

    def crop(self, image: Image) -> Image:
        """The part of ``image`` inside the box: a view, not a copy (empty if the box lies outside)."""
        return image[max(0, self.top) : max(0, self.bottom), max(0, self.left) : max(0, self.right)]
