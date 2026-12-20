"""Detect the v255 Lie Detector captcha panel: an adapter over maple_solver.lie_detector.panel (ADR-0009).

The panel is found by its layout (two rectangles: the 240x220 panel and its 196x44 strip) and,
once found, followed by its strip alone. How, and the numbers behind the thresholds, are in
``maple_solver.lie_detector.panel``.

This module keeps the names legacy callers use (the Notifier, the controller in
src/game/lie_detector.py, the simulator tool and the tests): the thresholds and layout
constants, ``find_panel``, ``layout_score``, ``strip_score``, ``strip_box``, ``input_point`` and
``CaptchaDetector``, with legacy's return values (plain tuples, ``last_loc``). The outline
template is made once, at import, as before.
"""

from maple_solver.lie_detector.panel import (
    BORDER_INSET,
    BORDER_WEIGHT,
    CANDIDATES,
    CHECK_PAD,
    CONFIRM_CHECKS,
    DETECT_THRESHOLD,
    EDGE_THRESHOLD,
    INPUT_DY,
    MARGIN,
    MARGIN_ROWS_ABOVE,
    MATCH_THRESHOLD,
    NMS_PX,
    OUTLINE_PX,
    PANEL_H,
    PANEL_OUTLINE_WEIGHT,
    PANEL_W,
    REFINE_PX,
    SEARCH_SCALE,
    STRIP,
    STRIP_SLACK_PX,
    STRIP_THRESHOLD,
    TALL_PANEL_EXTRA,
    PanelDetector,
    PanelFinder,
    input_point,
    layout_score,
    strip_box,
    strip_score,
)

__all__ = ['BORDER_INSET', 'BORDER_WEIGHT', 'CANDIDATES', 'CHECK_PAD', 'CONFIRM_CHECKS', 'DETECT_THRESHOLD',
           'EDGE_THRESHOLD', 'INPUT_DY', 'MARGIN', 'MARGIN_ROWS_ABOVE', 'MATCH_THRESHOLD', 'NMS_PX', 'OUTLINE_PX',
           'PANEL_FINDER', 'PANEL_H', 'PANEL_OUTLINE_WEIGHT', 'PANEL_W', 'REFINE_PX', 'SEARCH_SCALE', 'STRIP',
           'STRIP_SLACK_PX', 'STRIP_THRESHOLD', 'TALL_PANEL_EXTRA', 'CaptchaDetector', 'find_panel', 'input_point',
           'layout_score', 'strip_box', 'strip_score']

PANEL_FINDER = PanelFinder()   # the outline template, made once (legacy made it at import too)


def find_panel(frame):
    """(score, panel top-left) of the most panel-like spot, or (0.0, None)."""
    return tuple(PANEL_FINDER.find(frame))


class CaptchaDetector(PanelDetector):
    """Confirms the panel over CONFIRM_CHECKS consecutive checks; fires once per appearance."""

    def __init__(self, threshold=DETECT_THRESHOLD, confirm=CONFIRM_CHECKS):
        super().__init__(PANEL_FINDER, threshold, confirm)

    def present(self, frame, panel_loc=None):
        """Single check: is a panel on this frame (at ``panel_loc`` if given)?"""
        return super().present(frame, panel_loc)

    @property
    def last_loc(self):
        """The panel's top-left at the latest check (None when nothing was found)."""
        return self.last_at
