"""Read the v255 Lie Detector captcha strip.

The strip is animated: the answer letters swing together in a small loop and
fade in and out, each on its own clock, among faded copies of the answer,
blinking lines and grain. One frame never shows the whole answer, so a
reading is a run of frames (READ_FRAMES of them, about 2.5 s).

Three small networks read it (trained in the bubut repo, lie_detector/ocr: on
simulated strips, then on the recorded real ones). Each turns every frame
into features per strip column, fuses them over the frames (the mean and the
mean of the strongest quarter, so a letter that is vivid in few frames still
counts) and scores every letter per column for CTC decoding. Each network
reads its own text; the answer is the one of those texts that the three find
most likely together (``vote``). On 18 real strips, each read by networks
that had not trained on it (2026-12-11): single networks 13-16 right, the
three together 16.

The eight letters whose capital is the small form drawn bigger (c o s u v w
x z) are one class each and are answered in lower case.

Pure CV / model code: no input, no capture. The panel and strip are located
by src/detection/lie_detector.py; the controller is src/game/lie_detector.py.
"""

import json
import math
import os
from collections import namedtuple

import cv2
import numpy as np

MODEL_DIR = os.path.join(os.path.dirname(__file__), '../../assets/detection/lie_detector/captcha_clip')
META_FILE = 'reader.json'       # charset (classes 1..), top_share (fusion), models (file name stems)
MODEL_W, MODEL_H = 192, 48
READ_FRAMES = 70                # frames of one reading: what the networks were tested with
MIN_ANSWER_LEN = 3
BLANK = 0                       # the CTC class for "no letter in this column"

# answer: the text to type; agreement: share of the networks that read exactly it;
# texts: each network's own reading, in the order of the meta file's ``models``.
Reading = namedtuple('Reading', 'answer agreement texts')
NO_READING = Reading('', 0.0, ())


def crop_strip(frame, strip_box):
    """The strip resized to the model input (BGR uint8)."""
    x, y, w, h = strip_box
    return cv2.resize(frame[y:y + h, x:x + w], (MODEL_W, MODEL_H), interpolation=cv2.INTER_LINEAR)


class ClipModel:
    """One trained network: the frames of a reading -> log-probability of each class per column."""

    def __init__(self, frames_path, head_path, top_share):
        self._frames = cv2.dnn.readNetFromONNX(frames_path)
        self._head = cv2.dnn.readNetFromONNX(head_path)
        self._top_share = top_share

    def log_probs(self, blob):
        """blob: T x 3 x MODEL_H x MODEL_W (BGR 0..1) -> W x classes."""
        self._frames.setInput(blob)
        features = self._frames.forward()
        self._head.setInput(fuse(features, self._top_share))
        logits = self._head.forward()[0, :, 0, :].T
        return log_softmax(logits)


class ClipReader:
    """The trained networks together, run through cv2.dnn (no extra runtime)."""

    def __init__(self, model_dir=MODEL_DIR):
        meta = _load_meta(model_dir)
        self._charset = meta['charset'] if meta else ''
        self._models = []
        try:
            self._models = _load_models(model_dir, meta) if meta else []
        except cv2.error as error:
            # A file this OpenCV build cannot run: no reader (the solver then hands over to a human).
            print(f"[LieDetector] captcha networks not usable: {error}")
        self.available = bool(self._models)

    def read(self, strips):
        """strips: the MODEL_H x MODEL_W BGR crops of one reading, in order -> Reading."""
        if not self._models or len(strips) == 0:
            return NO_READING
        blob = cv2.dnn.blobFromImages(list(strips), 1 / 255.0, (MODEL_W, MODEL_H), swapRB=False, crop=False)
        return vote([model.log_probs(blob) for model in self._models], self._charset)


def _model_file(model_dir, name, part):
    return os.path.join(model_dir, f'{name}_{part}.onnx')


def _load_models(model_dir, meta):
    """The networks of ``meta``, each tried on a one-frame and a full reading (cv2.error if one
    cannot run them); none if a network's classes are not the meta file's letters."""
    models = []
    for name in meta['models']:
        model = ClipModel(_model_file(model_dir, name, 'frames'), _model_file(model_dir, name, 'head'),
                          meta['top_share'])
        for frames in (1, READ_FRAMES):
            classes = model.log_probs(np.zeros((frames, 3, MODEL_H, MODEL_W), np.float32)).shape[1]
        if classes != len(meta['charset']) + 1:
            print(f"[LieDetector] captcha network {name!r}: {classes} classes, not the meta file's letters")
            return []
        models.append(model)
    return models


def _load_meta(model_dir):
    """The reader's settings, or None unless the file and every network it names are there."""
    path = os.path.join(model_dir, META_FILE)
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as handle:
        meta = json.load(handle)
    files = [_model_file(model_dir, name, part) for name in meta['models'] for part in ('frames', 'head')]
    if not files or not all(os.path.exists(f) for f in files):
        return None
    return meta


def log_softmax(logits):
    """Along the last axis."""
    z = logits - logits.max(axis=-1, keepdims=True)
    return z - np.log(np.exp(z).sum(axis=-1, keepdims=True))


def fuse(features, top_share):
    """T x C x 1 x W frame features -> 1 x 2C x 1 x W: per channel and column, the mean over the
    frames and the mean of the strongest ``top_share`` of them (as the networks were trained)."""
    top = max(1, math.ceil(top_share * len(features)))
    strongest = np.sort(features, axis=0)[-top:].mean(axis=0)
    fused = np.concatenate([features.mean(axis=0), strongest], axis=0)
    return fused[None].astype(np.float32)


def best_path(log_probs, charset):
    """CTC best path of one network: W x classes -> text (repeats merged, blanks dropped)."""
    text, last = [], BLANK
    for cls in log_probs.argmax(axis=1).tolist():
        if cls != BLANK and cls != last:
            text.append(charset[cls - 1])
        last = cls
    return ''.join(text)


def ctc_log_likelihood(log_probs, text, charset):
    """log P(text) under one network's W x classes log-probabilities: every way of placing the
    letters over the columns counts (the CTC forward pass), so two networks that put a letter's
    peak in different columns can still be compared on the same text."""
    states = [BLANK]
    for ch in text:
        states += [1 + charset.index(ch), BLANK]
    states = np.array(states)
    # A letter may be entered straight from the letter before it, unless the two are the same.
    skip_ok = np.zeros(len(states), bool)
    skip_ok[2:] = (states[2:] != BLANK) & (states[2:] != states[:-2])
    alpha = np.full(len(states), -np.inf)
    alpha[:2] = log_probs[0, states[:2]]
    for column in log_probs[1:]:
        step = np.full_like(alpha, -np.inf)
        step[1:] = alpha[:-1]
        skip = np.full_like(alpha, -np.inf)
        skip[2:] = np.where(skip_ok[2:], alpha[:-2], -np.inf)
        alpha = np.logaddexp(np.logaddexp(alpha, step), skip) + column[states]
    return float(np.logaddexp.reduce(alpha[-2:]))


def vote(log_probs, charset):
    """The Reading of several networks' W x classes log-probabilities.

    Each network's best path is a candidate; the answer is the candidate with the highest summed
    log-likelihood over all networks. (Averaging the networks' columns before decoding does not
    work: each puts a letter's peak in its own column. On the held-out real strips this rule read
    89 % of the readings right, the most-common-text rule 86 %.) A text too short to be an answer
    is a candidate only if every network read one: a network that saw nothing must not win with
    "nothing" over the others' answer."""
    if not log_probs:
        return NO_READING
    texts = [best_path(lp, charset) for lp in log_probs]
    candidates = sorted({text for text in texts if len(text) >= MIN_ANSWER_LEN}) or sorted(set(texts))
    scores = {}
    for text in candidates:
        scores[text] = sum(ctc_log_likelihood(lp, text, charset) for lp in log_probs)
    answer = max(scores, key=lambda text: scores[text])
    return Reading(answer, texts.count(answer) / len(texts), tuple(texts))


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
