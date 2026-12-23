"""The figure-tracking Lie Detector: where the one shape that moves by itself is, from its lock-on to the end.

A textured field pans and warps, with copies of one shape (decoys) drawn into it. The target
stands white and still through a countdown, then moves and turns on its own path and fades
within one or two seconds; the cursor must stay on it. ``lock`` finds the white shape in the
countdown and tells the standby window from the game. Two trackers follow it afterwards:
``paths``, the default (several possible paths at once, on the evidence of ``own_motion``), and
``tracker``, the older one (the particle filter of ``pose_filter`` on the cues of ``cues`` and
the background of ``background``, with ``motion`` as a second opinion). ``choice`` says which
one plays, and lets the filter go on when the path tracker fails. ``field`` is a frame as all of
them see it, ``template`` the shape at any angle, ``cursor`` the point the mouse goes to.

Frames in, a point out: nothing here moves the mouse, waits, captures, prints or reads a
setting (ADR-0008). Ported from the legacy ``src/detection/figure``; the parity tests in
``tests/parity/test_figure_parity.py`` hold it to that code.
"""
