"""The Violetta Lie Detector: which slot the made-up Violetta ends in, turn after turn.

Four figures stand in four slots, one of them made up. They turn their backs, change places
for about 4.4 s and settle, and the game takes the answer: the button under the made-up one.
``reveal`` reads where she starts; ``figures`` finds the figures in every frame with a small
network; ``shuffle`` decides which start slot ended in which slot, by one global fit (``fit``
for one move, ``moves`` for several, on ``tracklets`` and ``paths``) or, when that has no
answer, by two greedy passes (``two_pass``); ``window`` says whether the window is there and
whether it takes the answer; ``tracker`` puts them together, turn by turn. Frames in, a slot
out: nothing here clicks, waits, captures or reads a setting (ADR-0008).

Ported from the legacy ``src/detection/violetta_tracker.py`` and
``src/detection/violetta_fit.py``; the parity tests in ``tests/parity/test_violetta_parity.py``
hold it to that code.
"""
