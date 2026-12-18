"""Difference hashes: a cheap look at whether a picture is roughly there before a template match.

A difference hash (dHash) shrinks a grayscale picture to ``size + 1`` by
``size`` pixels and keeps one bit per pair of neighbours in a row: whether
the right one is brighter. Two pictures are alike when few bits differ.
"""

from __future__ import annotations

import cv2

from ..frames import Image

HASH_SIZE = 8  # an 8 by 8 grid: a 64-bit hash
MAX_DISTANCE = 10  # bits that may differ for a picture still to count as the same


def dhash(gray: Image, hash_size: int = HASH_SIZE) -> int:
    """The difference hash of a grayscale picture; bit ``i`` is pair ``i`` in row order."""
    small = cv2.resize(gray, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    brighter = small[:, 1:] > small[:, :-1]
    return sum(1 << bit for bit, on in enumerate(brighter.flatten()) if on)


def distance(first: int, second: int) -> int:
    """How many bits differ between two hashes (the Hamming distance)."""
    return (first ^ second).bit_count()


def resembles(gray: Image, template_hash: int, hash_size: int = HASH_SIZE, max_distance: int = MAX_DISTANCE) -> bool:
    """True if the hash of ``gray`` is at most ``max_distance`` bits from ``template_hash``."""
    return distance(dhash(gray, hash_size), template_hash) <= max_distance
