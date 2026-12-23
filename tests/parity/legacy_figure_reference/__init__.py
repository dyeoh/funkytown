"""Frozen copy of the legacy figure trackers, for parity tests and the live check only.

Copied verbatim from ``develop`` @ 1f41eed2, the base of this port: every module of
``src/detection/figure/`` under its own name. The legacy modules were reduced to adapters over
``maple_solver.figure`` (ADR-0009); these files keep what they did, so ``test_figure_parity.py``
can go on comparing the new code with it. Do not edit them and do not import them outside
``tests/parity`` and ``tests/live``.

Verbatim, except the lines marked ``# reference:``: each module imports the others from here.
The other ports froze their legacy code in one file. This one is a folder because the modules
give different values to the same names (``LEAD_S`` is 0.03 in ``cursor`` and 0.035 in
``pose_filter``, ``LAUNCH_TIMEOUT_S`` 4.0 in ``motion`` and 6.0 in ``pose_filter``), so in one file the
later ones would change what the earlier ones do.
"""
