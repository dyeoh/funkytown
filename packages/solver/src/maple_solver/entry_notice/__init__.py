"""The Lie Detector's entry notice ("starburst"): found in frames, confirmed, followed, and its text checked.

Before the Lie Detector itself a translucent blob with "<countdown> / Lie Detector Test /
Activated / To enter, first / Click N times" moves about the screen for 60 s and has to be
clicked N times. ``matching`` finds it by its four text lines on a stroke picture
(``strokes``), at any of a round of tilts; ``detector`` says when it is on screen;
``tracker`` follows one notice through its jumps for the clicker; ``text`` is a learned
second look at a sighting's text. Frames in, sightings and decisions out: nothing here
clicks, waits, captures or reads a setting (ADR-0008).

Ported from the legacy ``src/detection/starburst.py`` and ``src/detection/starburst_text.py``;
the parity tests in ``tests/parity/test_entry_notice_parity.py`` hold it to that code.
"""
