"""Figure-tracking Lie Detector: lock on to the white shape, then follow it after it fades.

Adapters over ``maple_solver.figure`` (ADR-0009), one per legacy module, for the solver
(``src/modules/figure_solver.py``), the notifier, the tests and the research repository's scripts.

lock.py      the countdown lock-on (point and shape) and the standby window
choice.py    which tracker plays: paths.py (PathTracker), or tracker.py (FigureTracker) when it is set or fails
"""
