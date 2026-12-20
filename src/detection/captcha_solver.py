"""Read the v255 Lie Detector captcha strip: an adapter over maple_solver.captcha (ADR-0009).

The reading is done by maple_solver: three small networks (checked against
assets/models.toml before they load) read a run of strip frames, READ_FRAMES of them
(about 2.5 s), and vote; a second answer, ``listed``, weighs the readings by the game's
NPC and monster names (src/detection/captcha_names.py). Both are logged; the controller
decides which one is typed (the names, unless the setting lie_detector.name_list is false).

This module keeps what is legacy-only:

* the names the controller and the tests use (``ClipReader``, ``Reading``, ``NO_READING``,
  ``crop_strip``, ``READ_FRAMES``, ``MIN_ANSWER_LEN``) and ``replay`` for recorded strips;
* when the networks load: when a ClipReader is made, on the thread that makes it, as before;
* the lines legacy printed.

Pure CV / model code: no input, no capture. The panel and strip are located by
src/detection/lie_detector.py; the controller is src/game/lie_detector.py.
"""

from collections import namedtuple
from pathlib import Path

import cv2
import numpy as np
from maple_core.timing import Deadline
from maple_solver.captcha.answer import MIN_ANSWER_LEN, NAME_SEARCH_S
from maple_solver.captcha.reader import (
    CAPTCHA_MODEL_ID,
    MODEL_H,
    MODEL_W,
    READ_FRAMES,
    NetworkClassesError,
    crop_strip,
    load_captcha_reader,
)
from maple_solver.loading import ModelSlot
from maple_solver.manifest import ModelError, ModelFault, NoModel

from src.detection.captcha_names import load_names

MODELS_FILE = Path(__file__).resolve().parents[2] / 'assets' / 'models.toml'
LOAD_WAIT_S = 600.0             # the load runs on the caller's thread: nobody else holds the slot

# answer: the networks' vote; agreement: share of the networks that read exactly it;
# texts: each network's own reading, in the order of the meta file's ``models``;
# listed: the answer with the names weighed in, spelled as to type it ('' without a name list).
Reading = namedtuple('Reading', 'answer agreement texts listed', defaults=('',))
NO_READING = Reading('', 0.0, ())

__all__ = ['MIN_ANSWER_LEN', 'MODEL_H', 'MODEL_W', 'MODELS_FILE', 'NO_READING', 'READ_FRAMES', 'ClipReader',
           'Reading', 'crop_strip', 'replay']


class ClipReader:
    """The trained networks together (maple_solver's CaptchaReader), loaded when made."""

    def __init__(self, manifest=None, names=None):
        manifest = MODELS_FILE if manifest is None else Path(manifest)
        self._load_error = None
        self.model = ModelSlot(CAPTCHA_MODEL_ID, lambda: self._load(manifest))
        loaded = self.model.get(Deadline.after(LOAD_WAIT_S))
        self._reader = None
        if isinstance(loaded, NoModel):
            line = _unusable_line(loaded, self._load_error)
            if line is not None:
                print(line)
        else:
            self._reader = loaded
        # an error's traceback holds the loader's frame, and with it the networks loaded before the fault
        self._load_error = None
        self.available = self._reader is not None
        self._names = names if names is not None else load_names()
        if self.available and self._names is None:
            print("[LieDetector] no name list: readings without the names")

    def read(self, strips):
        """strips: the MODEL_H x MODEL_W BGR crops of one reading, in order -> Reading."""
        if self._reader is None or len(strips) == 0:
            return NO_READING
        reading = self._reader.read(strips, names=self._names)
        if reading.names_timed_out:
            print(f"[LieDetector] name search over {NAME_SEARCH_S:.1f} s: the vote's answer")
        return Reading(reading.answer, reading.agreement, reading.texts, reading.listed)

    def _load(self, manifest):
        """maple_solver's loader; its error is kept, so the line legacy printed can be printed after the load."""
        try:
            return load_captcha_reader(manifest, CAPTCHA_MODEL_ID)
        except ModelError as error:
            self._load_error = error
            raise


def _unusable_line(no_model, error):
    """The line legacy printed when the networks could not be used; None where it printed none."""
    if no_model.fault is ModelFault.MISSING:
        return None  # a file of the reader is missing: legacy had no reader and said nothing
    if isinstance(error, NetworkClassesError):
        return f"[LieDetector] captcha network {error.network!r}: {error.classes} classes, not the meta file's letters"
    cause = getattr(error, '__cause__', None)
    if isinstance(cause, cv2.error):
        return f"[LieDetector] captcha networks not usable: {cause}"  # OpenCV's own words, as legacy printed them
    return f"[LieDetector] captcha networks not usable: {no_model.detail}"


def replay(path):
    """Re-read a recorded strips.npz (logs/captcha/<ts>/) offline: READ_FRAMES at a time, per attempt."""
    data = np.load(path)
    strips = data['strips']
    attempts = data['attempt'] if 'attempt' in data.files else np.zeros(len(strips), int)
    reader = ClipReader()
    for attempt in np.unique(attempts):
        own = strips[attempts == attempt]
        for start in range(0, len(own), READ_FRAMES):
            reading = reader.read(own[start:start + READ_FRAMES])
            print(f"attempt {attempt} frames {start:4d}-{min(len(own), start + READ_FRAMES) - 1:4d}: "
                  f"{reading.answer!r} (agreement {reading.agreement:.2f}, each {list(reading.texts)})")


if __name__ == '__main__':
    import sys
    replay(sys.argv[1])
