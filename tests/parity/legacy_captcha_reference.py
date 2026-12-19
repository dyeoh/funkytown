# ruff: noqa: E402, E501 (verbatim legacy lines, two modules in one file)
"""Frozen copy of the legacy captcha reader, for parity tests and the live check only.

Copied verbatim from ``main`` @ 21c7abf7 (= ``develop`` @ 86c8bcd1, the base of the solver
ports): ``src/detection/captcha_names.py`` (the NPC and monster names), then
``src/detection/captcha_solver.py`` (the three networks, their vote and the answer with the
names). ``legacy-baseline`` (main @ 1d3b7a9b) holds an older reader, from before the names
(#55) and the networks of 2026-12-18 (#56); the fleet has run this one since 2026-12-18. The
legacy copies were deleted when the legacy bot adopted ``maple_solver.captcha`` (ADR-0009);
this file keeps what they did, so ``test_captcha_parity.py`` can go on comparing the new code
with it. Do not edit it and do not import it outside ``tests/parity`` and ``tests/live``.

Verbatim, except the line marked ``# reference:``: the reader imported the names module,
which is the first part of this file. ``MODEL_DIR`` and ``NAMES_FILE`` are kept as they were
written: from ``tests/parity`` they resolve to the same ``assets/detection/lie_detector/captcha_clip``
folder as they did from ``src/detection``.
"""

# --- src/detection/captcha_names.py ---------------------------------------------------------

"""The game's NPC and monster names, as a guide for reading the Lie Detector captcha.

Every known captcha answer (31 of 31, MSEA 2026-12) is a piece of an NPC or
monster name with the spaces taken out and any symbols kept: Pac Pinky ->
``PacPin``, Orange Mushroom -> ``angeM``, Dave & Iris -> ``Dave&Ir``. 28 lie
inside one name; 3 run across two names side by side, the second one from its
start: Airu + Sl(y), Biner + Ba..., Mr.Du + Boogi(e). The game ignores case.

The list comes from the game's own strings (tools/make_captcha_names.py, rerun
after a game patch): one name per line, whitespace removed, ASCII only.
"""

import os
from collections import Counter

NAMES_FILE = os.path.join(os.path.dirname(__file__), '../../assets/detection/lie_detector/captcha_clip/names.txt')

# NameList.kind
PIECE = 'piece'   # inside one name
JOIN = 'join'     # the end of one name, then the start of another


def letters_of(text):
    """The ASCII letters of TEXT, lower case: how a name is compared with a reading."""
    return ''.join(ch for ch in text if ch.isascii() and ch.isalpha()).lower()


class NameList:
    """Lookups of readings in the names (letters only, any case)."""

    def __init__(self, names):
        self._names = [name for name in names if letters_of(name)]
        self._plain = [letters_of(name) for name in self._names]
        # One string to search: a piece never runs over a line break.
        self._blob = '\n'.join(self._plain)
        self._ends = {plain[k:] for plain in self._plain for k in range(len(plain))}
        self._starts = {plain[:k] for plain in self._plain for k in range(1, len(plain) + 1)}

    @classmethod
    def load(cls, path=NAMES_FILE):
        """The list in PATH, or None if the file is missing or empty."""
        if not os.path.exists(path):
            return None
        with open(path, encoding='utf-8') as handle:
            names = [line.strip() for line in handle]
        loaded = cls(names)
        if not loaded._names:
            return None
        return loaded

    def __len__(self):
        return len(self._names)

    def kind(self, text):
        """PIECE, JOIN or None for a reading (letters only)."""
        plain = text.lower()
        if not plain:
            return None
        if plain in self._blob:
            return PIECE
        for cut in range(1, len(plain)):
            if plain[:cut] in self._ends and plain[cut:] in self._starts:
                return JOIN
        return None

    def spelling(self, text):
        """What to type for the reading TEXT: TEXT itself, or the names' form of it with symbols.

        A symbol is put back only when every name that holds the piece has one there: ``rDoo``
        and ``MYMap`` passed as typed although other names would have given ``rDo'o`` (Summer
        Do'oul) and ``MY]Map`` ([MY] Maple Firecracker). ``Dave&Ir`` has only Dave & Iris."""
        forms = self._forms(text.lower())
        if not forms or any(form.isalpha() for form in forms):
            return text
        return forms.most_common(1)[0][0]

    def _forms(self, plain):
        """{the names' spelling of the letters PLAIN, symbols included: how many times}."""
        forms = Counter()
        if not plain:
            return forms
        for name, name_plain in zip(self._names, self._plain):
            start = name_plain.find(plain)
            if start < 0:
                continue
            at = [i for i, ch in enumerate(name) if ch.isascii() and ch.isalpha()]
            while start >= 0:
                forms[name[at[start]:at[start + len(plain) - 1] + 1]] += 1
                start = name_plain.find(plain, start + 1)
        return forms


# --- src/detection/captcha_solver.py --------------------------------------------------------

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
three together 16. The networks here are those of 2026-12-18, fine-tuned on 37
real strips; on the 20 readings recorded since 2026-12-12, each read by
networks that had not trained on its word: 14 right as before, 18 with the
names (17 before), and the true answers found more likely.

The eight letters whose capital is the small form drawn bigger (c o s u v w
x z) are one class each and are answered in lower case.

Every answer is a piece of an NPC or monster name (src/detection/captcha_names.py),
so a second answer, ``listed``, also weighs the texts the networks find nearly
as likely by whether they are such a piece (``name_answer``). On 18 real
readings no network had trained on (2026-12-18): the vote 11 right, the names
15. It is logged next to the vote; the controller decides which one is typed
(the names, unless the setting lie_detector.name_list is false).

Pure CV / model code: no input, no capture. The panel and strip are located
by src/detection/lie_detector.py; the controller is src/game/lie_detector.py.
"""

import json
import math
import os
import time
from collections import namedtuple

import cv2
import numpy as np

# reference: `from src.detection.captcha_names import JOIN, PIECE, NameList` dropped: they are defined above

MODEL_DIR = os.path.join(os.path.dirname(__file__), '../../assets/detection/lie_detector/captcha_clip')
META_FILE = 'reader.json'       # charset (classes 1..), top_share (fusion), models (file name stems)
MODEL_W, MODEL_H = 192, 48
READ_FRAMES = 70                # frames of one reading: what the networks were tested with
MIN_ANSWER_LEN = 3
MAX_ANSWER_LEN = 9              # answers seen: 4 to 7 letters
BLANK = 0                       # the CTC class for "no letter in this column"

# The names' weight, in log-likelihood summed over the three networks. 12 for a piece of one name
# read best (11 -> 15 of 18; any of 9..20 gave 14 or 15); a join is far likelier by chance (many
# more ends and starts than pieces), so it gets less: 0..9 changed nothing at 12, at 15 it kept
# BinerBa, at 12 for both it typed FuryPu.
NAME_BONUS = 12.0
JOIN_BONUS = 4.0
BEAM_WIDTH = 40                 # texts kept per network by the prefix beam search
BEAM_LETTERS = 8                # classes tried per column (the likeliest ones) ...
BEAM_FLOOR = -9.0               # ... unless less likely than this (log-probability)
NAME_SEARCH_S = 3.0             # longer than this (0.4 s at most on the 18): the vote's answer

# answer: the networks' vote; agreement: share of the networks that read exactly it;
# texts: each network's own reading, in the order of the meta file's ``models``;
# listed: the answer with the names weighed in, spelled as to type it ('' without a name list).
Reading = namedtuple('Reading', 'answer agreement texts listed', defaults=('',))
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

    def __init__(self, model_dir=MODEL_DIR, names=None):
        meta = _load_meta(model_dir)
        self._charset = meta['charset'] if meta else ''
        self._models = []
        try:
            self._models = _load_models(model_dir, meta) if meta else []
        except cv2.error as error:
            # A file this OpenCV build cannot run: no reader (the solver then hands over to a human).
            print(f"[LieDetector] captcha networks not usable: {error}")
        self.available = bool(self._models)
        self._names = names if names is not None else NameList.load()
        if self.available and self._names is None:
            print("[LieDetector] no name list: readings without the names")

    def read(self, strips):
        """strips: the MODEL_H x MODEL_W BGR crops of one reading, in order -> Reading."""
        if not self._models or len(strips) == 0:
            return NO_READING
        blob = cv2.dnn.blobFromImages(list(strips), 1 / 255.0, (MODEL_W, MODEL_H), swapRB=False, crop=False)
        log_probs = [model.log_probs(blob) for model in self._models]
        reading = vote(log_probs, self._charset)
        if self._names is None:
            return reading
        return reading._replace(listed=name_answer(log_probs, self._charset, reading, self._names))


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


def name_answer(log_probs, charset, reading, names, time_limit=NAME_SEARCH_S):
    """The answer with the names weighed in, spelled as to type it (symbols put back by ``names``).

    Candidates: each network's BEAM_WIDTH likeliest texts and its best path, and every one-letter
    change, insertion or drop of those best paths that is a piece of a name or a join of two (the
    rest cannot win: they get no bonus and the networks find them less likely). Score: the summed
    log-likelihood over the networks plus NAME_BONUS or JOIN_BONUS. A reading too short to answer,
    or a search past ``time_limit``, keeps the vote's answer."""
    if len(reading.answer) < MIN_ANSWER_LEN:
        return reading.answer
    deadline = time.perf_counter() + time_limit
    best, best_score = reading.answer, _name_score(log_probs, charset, reading.answer, names)
    for text in _name_candidates(log_probs, charset, reading, names):
        if time.perf_counter() > deadline:
            print(f"[LieDetector] name search over {time_limit:.1f} s: the vote's answer")
            return reading.answer
        score = _name_score(log_probs, charset, text, names)
        if score > best_score:
            best, best_score = text, score
    return names.spelling(best)


def _name_score(log_probs, charset, text, names):
    """Summed log-likelihood of TEXT plus its name bonus."""
    score = sum(ctc_log_likelihood(lp, text, charset) for lp in log_probs)
    kind = names.kind(text)
    if kind == PIECE:
        return score + NAME_BONUS
    if kind == JOIN:
        return score + JOIN_BONUS
    return score


def _name_candidates(log_probs, charset, reading, names):
    """The texts ``name_answer`` scores (sorted, so its result never depends on set order)."""
    texts = set(reading.texts)
    for lp in log_probs:
        texts.update(prefix_beam(lp, charset))
    for text in set(reading.texts):
        texts.update(edit for edit in one_letter_edits(text, charset) if names.kind(edit) is not None)
    return sorted(text for text in texts if MIN_ANSWER_LEN <= len(text) <= MAX_ANSWER_LEN)


def prefix_beam(log_probs, charset, width=BEAM_WIDTH):
    """CTC prefix beam search of one network: its ``width`` likeliest texts."""
    # text -> (log P of the columns so far ending in blank, ... ending in the text's last letter)
    beams = {'': (0.0, -np.inf)}
    for column in log_probs:
        tried = [int(k) for k in np.argsort(-column)[:BEAM_LETTERS] if k != BLANK and column[k] > BEAM_FLOOR]
        grown = {}
        for text, (ends_blank, ends_letter) in beams.items():
            _grow(grown, text, ends_blank, ends_letter, column, tried, charset)
        ranked = sorted(grown.items(), key=lambda item: -np.logaddexp(*item[1]))
        beams = dict(ranked[:width])
    return list(beams)


def _grow(grown, text, ends_blank, ends_letter, column, tried, charset):
    """Every way TEXT goes on through one more column, added into GROWN."""
    total = np.logaddexp(ends_blank, ends_letter)
    _add_path(grown, text, total + column[BLANK], -np.inf)
    for k in tried:
        ch = charset[k - 1]
        if text and text[-1] == ch:
            _add_path(grown, text, -np.inf, ends_letter + column[k])      # the same letter held on
            _add_path(grown, text + ch, -np.inf, ends_blank + column[k])  # a double letter needs a blank between
        else:
            _add_path(grown, text + ch, -np.inf, total + column[k])


def _add_path(grown, text, ends_blank, ends_letter):
    old_blank, old_letter = grown.get(text, (-np.inf, -np.inf))
    grown[text] = (np.logaddexp(old_blank, ends_blank), np.logaddexp(old_letter, ends_letter))


def one_letter_edits(text, charset):
    """TEXT with one letter of CHARSET changed, inserted or dropped (TEXT itself not included)."""
    edits = set()
    for i in range(len(text) + 1):
        edits.update(text[:i] + ch + text[i:] for ch in charset)
        if i < len(text):
            edits.add(text[:i] + text[i + 1:])
            edits.update(text[:i] + ch + text[i + 1:] for ch in charset)
    edits.discard(text)
    return edits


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
