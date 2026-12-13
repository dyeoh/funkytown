"""The frozen legacy reference is the legacy code, statement for statement.

This test exists only while the live legacy copies do: it is deleted in the commit
that deletes them (the adapter commit), having shown that the reference kept for the
parity tests is what legacy actually ran.
"""

import ast
import inspect
import sys
import textwrap

import pytest

from . import legacy_capture_reference as reference

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the legacy capture imports Windows libraries")


def _source(obj) -> str:
    """The code of ``obj`` as a syntax tree dump: comments and layout do not count, every token does."""
    return ast.dump(ast.parse(textwrap.dedent(inspect.getsource(obj))))


def test_the_torn_image_rules_are_copied_verbatim():
    from src.modules import capture

    for name in ("has_unwritten_pixels", "tile_centres", "torn_tiles"):
        assert _source(getattr(reference, name)) == _source(getattr(capture, name)), name
    assert _source(reference.LegacyCamera._skip_torn) == _source(capture._WGCWindowCamera._skip_torn)
    for name in ("TORN_STRIDE", "TILE_W", "TILE_H", "TILE_CONTENT_MIN", "FADE_SHARE", "TORN_MAX_STREAK", "DROP_BLACK_TILES"):
        assert getattr(reference, name) == getattr(capture, name), name


def test_the_statistics_are_copied_verbatim():
    from src.modules import capture_stats

    for name in ("_pct", "CaptureStats", "_torn_text"):
        assert _source(getattr(reference, name)) == _source(getattr(capture_stats, name)), name
    assert (reference.REPORT_EVERY_S, reference.AGE_LIMIT) == (capture_stats.REPORT_EVERY_S, capture_stats.AGE_LIMIT)
