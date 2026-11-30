"""Read the v255 Lie Detector captcha strip.

The strip is animated: the answer glyphs stay in place in vivid ink while
grey ghosts and decoy glyphs drift over it, and the answer glyphs themselves
fade in and out. A small per-column classifier (trained on synthetic strips
in the bubut repo, lie_detector/ocr) labels each frame's vivid glyph
centres; averaging those column probabilities over many frames leaves the
fixed glyphs and washes out the drifting decoys.

Pure CV / model code: no input, no capture. The panel and strip are
located by src/detection/lie_detector.py; the controller is
src/game/lie_detector.py.
"""

import os

import cv2
import numpy as np

MODEL_PATH = os.path.join(os.path.dirname(__file__), '../../assets/detection/lie_detector/captcha_v255.onnx')
CHARSET = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'
MODEL_W, MODEL_H = 192, 48

EVIDENCE_THRESHOLD = 0.12   # mean P(char) at a column over frames to call it a glyph
NEW_GLYPH_RATIO = 0.5       # a changed best char starts a new glyph once the old one drops below this share
MIN_ANSWER_LEN = 3

# Fusing the per-frame column probabilities (T x C x W) into one C x W map.
# Answer glyphs fade in and out: a mean over all frames dilutes a glyph that is
# vivid in only 15-20 % of them, so the top-k mean keeps each column's strongest frames.
FUSE_MEAN, FUSE_TOPK = 'mean', 'topk'
TOPK_SHARE = 0.2            # topk: share of frames kept per column and class
TOPK_MIN = 3
ALIGN_SHIFT = 1             # columns (4 px) a frame may be shifted to undo jitter
CONSENSUS_CHUNK = 10        # frames per chunk for the consensus ratio


def crop_strip(frame, strip_box):
    """The strip resized to the model input (BGR uint8)."""
    x, y, w, h = strip_box
    return cv2.resize(frame[y:y + h, x:x + w], (MODEL_W, MODEL_H), interpolation=cv2.INTER_LINEAR)


class StripReader:
    """ONNX per-column glyph classifier run through cv2.dnn (no extra runtime)."""

    def __init__(self, model_path=MODEL_PATH):
        self.available = os.path.exists(model_path)
        self._net = cv2.dnn.readNetFromONNX(model_path) if self.available else None

    def column_probs(self, strips):
        """strips: list of MODEL_H x MODEL_W BGR crops -> T x C x W softmax."""
        if self._net is None or not strips:
            return np.zeros((0, len(CHARSET) + 1, MODEL_W // 4), np.float32)
        blob = cv2.dnn.blobFromImages(strips, 1 / 255.0, (MODEL_W, MODEL_H), swapRB=False, crop=False)
        self._net.setInput(blob)
        logits = self._net.forward()[:, :, 0, :]
        return softmax(logits, axis=1)


def softmax(logits, axis=1):
    z = logits - logits.max(axis=axis, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=axis, keepdims=True)


def fuse(probs, method=FUSE_MEAN):
    """T x C x W per-frame softmax -> C x W evidence map."""
    if method == FUSE_TOPK:
        k = max(TOPK_MIN, int(round(TOPK_SHARE * len(probs))))
        k = min(k, len(probs))
        return np.sort(probs, axis=0)[-k:].mean(axis=0)
    return probs.mean(axis=0)


def align(probs, shift=ALIGN_SHIFT):
    """Shift each frame by up to ``shift`` columns to best match the mean glyph evidence (undo jitter)."""
    if len(probs) < 2 or shift <= 0:
        return probs
    reference = 1.0 - probs[:, 0, :].mean(axis=0)
    out = np.empty_like(probs)
    for t, frame in enumerate(probs):
        evidence = 1.0 - frame[0]
        best = max(range(-shift, shift + 1), key=lambda s: _overlap(evidence, reference, s))
        out[t] = _shifted(frame, best)
    return out


def _overlap(evidence, reference, s):
    """Dot product of ``evidence`` moved ``s`` columns with ``reference``, without wrapping round."""
    if s > 0:
        return float(np.dot(evidence[:-s], reference[s:]))
    if s < 0:
        return float(np.dot(evidence[-s:], reference[:s]))
    return float(np.dot(evidence, reference))


def _shifted(frame, s):
    """C x W frame moved ``s`` columns; uncovered columns are background."""
    if s == 0:
        return frame
    out = np.zeros_like(frame)
    out[0] = 1.0
    if s > 0:
        out[:, s:] = frame[:, :-s]
    else:
        out[:, :s] = frame[:, -s:]
    return out


def consensus(probs, answer, method=FUSE_MEAN, threshold=EVIDENCE_THRESHOLD, chunk=CONSENSUS_CHUNK):
    """Share of ``chunk``-frame slices that decode to ``answer`` on their own (1.0 if too few frames)."""
    chunks = [probs[i:i + chunk] for i in range(0, len(probs) - chunk + 1, chunk)]
    if len(chunks) < 2:
        return 1.0
    agree = sum(decode(c, threshold, method)[0] == answer for c in chunks)
    return agree / len(chunks)


def decode(probs, threshold=EVIDENCE_THRESHOLD, method=FUSE_MEAN):
    """probs: T x C x W per-frame softmax -> (answer, confidence 0..1).

    Columns whose best fused char probability clears the threshold are glyph
    columns; a run of them is one glyph unless its best char changes after
    the old char has faded. Confidence = the weakest glyph's peak evidence."""
    if len(probs) == 0:
        return '', 0.0
    mean = fuse(probs, method)[1:]         # chars only
    best = mean.argmax(axis=0)
    score = mean.max(axis=0)
    glyphs = []                            # [class, peak]
    for col in range(mean.shape[1]):
        cls, val = int(best[col]), float(score[col])
        if val < threshold:
            glyphs.append(None)
            continue
        current = glyphs[-1] if glyphs else None
        if current is None:
            glyphs.append([cls, val])
            continue
        if cls != current[0] and mean[current[0], col] < NEW_GLYPH_RATIO * val:
            glyphs.append([cls, val])
            continue
        if val > current[1]:
            current[0], current[1] = cls, val
    found = [g for g in glyphs if g is not None]
    text = ''.join(CHARSET[c] for c, _peak in found)
    confidence = min((peak for _c, peak in found), default=0.0)
    return text, confidence


def replay(path, window=40):
    """Re-read a recorded strips.npz (logs/captcha/<ts>/) offline: whole run and per window."""
    strips = list(np.load(path)['strips'])
    probs = StripReader().column_probs(strips)
    text, confidence = decode(probs)
    print(f"{len(strips)} frames: {text!r} (confidence {confidence:.2f})")
    for start in range(0, len(strips) - window + 1, window):
        part, conf = decode(probs[start:start + window])
        print(f"  frames {start:4d}-{start + window - 1:4d}: {part!r} ({conf:.2f})")


if __name__ == '__main__':
    import sys
    replay(sys.argv[1])
