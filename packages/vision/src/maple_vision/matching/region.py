"""Parts of an image to match in, so a search never covers the whole frame when it need not."""

from __future__ import annotations

from types import MappingProxyType

from ..frames import Image
from ..minimap.box import Box

QUARTERS = 4
WHOLE = (0, QUARTERS, 0, QUARTERS)

# Named parts of an image, as (top, bottom, left, right) in quarters of its height and width. The
# legacy bot names them; a quarter is taken as ``size * n // 4``, which equals its ``size // 2`` and
# ``size // 4`` for every size.
NAMED_REGIONS = MappingProxyType(
    {
        "top_left": (0, 2, 0, 2),
        "top_right": (0, 2, 2, 4),
        "bottom_left": (2, 4, 0, 2),
        "bottom_right": (2, 4, 2, 4),
        "top_half": (0, 2, 0, 4),
        "bottom_half": (2, 4, 0, 4),
        "left_half": (0, 4, 0, 2),
        "right_half": (0, 4, 2, 4),
        "top_quarter": (0, 1, 0, 4),
        "minimap_area": (0, 1, 0, 1),
    }
)


def named_region(name: str, height: int, width: int) -> Box:
    """The box of the part called ``name`` of an image ``height`` by ``width``; the whole image for an unknown name."""
    top, bottom, left, right = NAMED_REGIONS.get(name, WHOLE)
    return Box(
        left=width * left // QUARTERS,
        top=height * top // QUARTERS,
        right=width * right // QUARTERS,
        bottom=height * bottom // QUARTERS,
    )


def crop(image: Image, box: Box) -> Image:
    """``image[top:bottom, left:right]``: a view, with Python's slicing rules, the box not clamped first."""
    return image[box.top : box.bottom, box.left : box.right]
