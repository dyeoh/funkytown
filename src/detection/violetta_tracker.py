"""Violetta Lie Detector: which slot the made-up Violetta ends in, turn after turn.

Ported from the research repo (bubut lie_detector/solvers/violetta.py and
violetta_net.py, same author), where it is evaluated on the simulator and on
real recordings:

* Figures: a small CNN (assets/detection/lie_detector/violetta_net.onnx, run
  with cv2.dnn) gives a heatmap of figure centres along the stage; trained on
  simulator frames built from the game's own sprites, the look fitted to real
  footage (translucent figures under coloured spotlight cones).
* Turns: the game draws the select buttons cyan only while it takes the
  answer; the frames since the last answer window are fitted when they turn
  cyan. Real footage (normal mode): a turn is one continuous reshuffle of the
  four slots (any arrangement, ~2.4 s, near-constant speed), then a 0.6-0.9 s
  rest. The simulator's older swap-round model is fitted too; the lower cost wins.
* Start slot: the emphasis ring's orange arrow over her (a cursor over her
  face does not hide it), else the made-up face (npcSpecial) against the plain one.

Results (2026-12-02): simulator 12/12 episodes (48/48 turns) at 25 fps; real
KMS normal-mode video 4/4 turns as the player answered.
"""

import os
from dataclasses import dataclass
from itertools import combinations, permutations

import cv2
import numpy as np

ASSETS = os.path.join(os.path.dirname(__file__), '..', '..', 'assets')
NET_PATH = os.path.join(ASSETS, 'detection', 'lie_detector', 'violetta_net.onnx')
SPECIAL_PATH = os.path.join(ASSETS, 'game', 'ui.violetta.special.png')   # UIWindow7.img/lieDetector/npcSpecial/stand/0
PLAIN_PATH = os.path.join(ASSETS, 'game', 'ui.violetta.plain.png')       # .../npc/stand/0
FRAME_PATH = os.path.join(ASSETS, 'game', 'ui.violetta.frame.png')       # .../back1 (the window, 441x318)

WINDOW_W, WINDOW_H = 441, 318     # the window (back1) at the client's 1:1 scale

# figure network (bubut violetta_net.py)
NET_STRIP_Y = (130, 256)
NET_WIDTH = 441
NET_SCALE = 0.5
BIN_PX = 4
PEAK_MIN = 0.35
PEAK_SEP_BINS = 9

SLOTS = 4
STILL_PX = 10               # every figure within this of a slot: still
MIN_SHUFFLE_S = 0.6
MOTION_RUN = 3              # moving frames in a row that count as motion (one-frame blips ignored)
MOTION_GAP_S = 0.35         # motion blocks closer than this belong to the same shuffle
MIN_ROUND_FRAMES = 3        # a split whose round has fewer frames than this is rejected
BUTTON_ROW = (260, 300)     # select buttons, window px
FRAME_DIFF = 40             # per-pixel colour difference that still counts as the window frame
FRAME_MATCH = 0.5           # share of the frame's opaque pixels that must match
SLOT_CENTRES = (60, 164, 268, 372)   # figure centres at rest, window px (back layout: slots 104 apart)
REVEAL_STRIP = (120, 260)   # rows searched for the made-up / plain faces
REVEAL_HALF = 65            # px either side of a slot
ARROW_ROWS = (80, 135)      # where the emphasis ring's orange arrow is drawn above a figure
ARROW_HALF = 40
ARROW_DOMINANCE = 2.5       # the arrow decides when its slot has this many times the next one's
BUTTON_MARGIN = 10
BUTTON_ACTIVE = 0.4         # share of the button row that is cyan: the answer window (0.79 vs 0)
ROUNDS = range(2, 7)
CLIP_PX = 50.0
SHUFFLE_S = 2.5             # the client's info/shuffleAnimDelay (2500 ms): every shuffle's length
END_STEPS = 5               # shuffle end candidates between the last grey and the first cyan frame
RESHUFFLE_REST_S = (0.0, 1.5)   # real game: the figures rest this long before the buttons turn cyan
RESHUFFLE_LEN_S = (1.6, 2.8)    # one continuous reshuffle (client shuffleAnimDelay 2.5 s)
RESHUFFLE_STEP_S = 0.05
START_STEP_S = 0.025
LONGER_BY_S = 0.6           # motion seen this much earlier than SHUFFLE_S: search longer shuffles
CYAN_FRAMES = 2             # cyan buttons this many frames in a row: the answer window
REST_SAMPLES = 5            # still frames whose median is the first rest positions
FIT_WINDOW_S = 4.5          # frames fitted before the buttons turn cyan (shuffle <= 2.8 s + rest <= 1.5 s)


def legal_moves(n_slots: int = SLOTS) -> list[tuple[tuple[int, int], ...]]:
    """The 9 moves of a swap round: single pairs, and two disjoint pairs at once."""
    singles = [((a, b),) for a, b in combinations(range(n_slots), 2)]
    doubles = []
    for (a, b), (c, d) in combinations([p for (p,) in singles], 2):
        if len({a, b, c, d}) == 4 and (a, b) < (c, d):
            doubles.append(((a, b), (c, d)))
    return singles + doubles


MOVES = legal_moves()
# Real (KMS) footage: a turn is ONE continuous reshuffle of the four slots over ~2.4 s
# (any arrangement), at near-constant speed, then the figures rest 0.6-0.9 s before
# the buttons turn cyan. Every arrangement of the 4 slots (the identity excluded).
PERMUTATIONS = [p for p in permutations(range(SLOTS)) if p != tuple(range(SLOTS))]


def smoothstep(p):
    p = np.clip(p, 0.0, 1.0)
    return p * p * (3 - 2 * p)


def edge_map(image):
    """Gradient magnitude of the darkest channel (the coloured cones add light; outlines stay)."""
    dark = image.min(axis=2).astype(np.float32) if image.ndim == 3 else image.astype(np.float32)
    dark = cv2.GaussianBlur(dark, (3, 3), 0)
    return cv2.magnitude(cv2.Sobel(dark, cv2.CV_32F, 1, 0), cv2.Sobel(dark, cv2.CV_32F, 0, 1))


def _chamfer(det, pred):
    """Symmetric clipped chamfer between two 1-D point sets."""
    return float(_chamfer_rows(_pad([det]), np.asarray([pred], np.float64)).sum())


def _pad(dets):
    """Detections as an (F, SLOTS) array, NaN where fewer than SLOTS were found."""
    out = np.full((len(dets), SLOTS), np.nan)
    for i, d in enumerate(dets):
        out[i, :len(d)] = d[:SLOTS]
    return out


def _chamfer_rows(det, pred):
    """Per-frame symmetric clipped chamfer: det (F, K) with NaNs, pred (F, J) -> (F,)."""
    d = np.abs(det[:, :, None] - pred[:, None, :])          # F, K, J
    d = np.where(np.isnan(d), np.inf, d)
    pred_side = np.minimum(d.min(axis=1), CLIP_PX).sum(axis=1)
    det_side = np.minimum(d.min(axis=2), CLIP_PX)
    det_side = np.where(np.isnan(det), 0.0, det_side).sum(axis=1)
    missing = np.isnan(det).all(axis=1)
    return np.where(missing, CLIP_PX * pred.shape[1], pred_side + det_side)


def permuted_xs(rest, perm, p):
    """x of every figure at progress p (array, linear) of a reshuffle sending slot s to perm[s]."""
    p = np.clip(np.atleast_1d(np.asarray(p, np.float64)), 0.0, 1.0)[:, None]
    rest = np.asarray(rest, np.float64)
    dest = rest[list(perm)]
    return rest[None, :] + (dest - rest)[None, :] * p


def predicted_xs(rest, move, p):
    """x of every figure at progress p (0..1, scalar or array) of a round doing MOVE from REST."""
    p = np.atleast_1d(np.asarray(p, np.float64))
    s = smoothstep(p)[:, None]
    rest = np.asarray(rest, np.float64)[None, :]
    xs = np.repeat(rest, len(p), axis=0)
    for a, b in move:
        xs[:, a] = rest[0, a] + (rest[0, b] - rest[0, a]) * s[:, 0]
        xs[:, b] = rest[0, b] + (rest[0, a] - rest[0, b]) * s[:, 0]
    return xs


@dataclass
class ShuffleFit:
    moves: list              # swap rounds [((a, b),), ...], or [perm] for one reshuffle
    cost: float
    margins: list            # per round: 2nd best cost / best cost
    t0: float
    t1: float
    reshuffle: bool = False  # True: moves == [perm], slot s goes to perm[s]


def fit_shuffle(times, dets, rest, end_from, end_to, shuffle_s=SHUFFLE_S, first_motion=None, swap_rounds=False):
    """Best (number of rounds, moves) for the shuffle that ended between END_FROM and END_TO.

    The game opens the answer window (buttons cyan) the moment the shuffle ends,
    so the end lies between the last grey-button frame and the first cyan one,
    and the shuffle started SHUFFLE_S (the client's shuffleAnimDelay) before.
    With the true start and end the fit gets 60/60 simulated turns right.
    If motion was seen clearly earlier than that (a longer shuffle in some
    other difficulty), the length is searched as well.
    """
    best = None
    times = np.asarray(times, np.float64)
    dets = _pad(dets)
    reshuffle = _fit_reshuffle(times, dets, rest, end_from, end_to)
    if not swap_rounds:              # the real game: one reshuffle per turn (the swap search is ~10x slower)
        return reshuffle
    ends = np.linspace(end_from, end_to, END_STEPS)
    lengths = [shuffle_s]
    if first_motion is not None and end_to - first_motion > shuffle_s + LONGER_BY_S:
        lengths = list(np.arange(shuffle_s, end_to - first_motion + START_STEP_S, START_STEP_S * 2))
    for n in ROUNDS:
        for t1 in ends:
            for length in lengths:
                fit = _fit_n(times, dets, rest, t1 - length, t1, n)
                if fit is not None and (best is None or fit.cost < best.cost - 1e-6):
                    best = fit
    if reshuffle is not None and (best is None or reshuffle.cost < best.cost - 1e-6):
        best = reshuffle
    return best


def _fit_reshuffle(times, dets, rest, end_from, end_to):
    """Best single reshuffle (any arrangement, linear) ending REST_GAP before the answer opens."""
    best_cost, best_fit = None, None
    rest_arr = np.repeat(np.asarray(rest)[None, :], len(times), 0)
    still_cost = _chamfer_rows(dets, rest_arr)
    for t1 in np.arange(end_from - RESHUFFLE_REST_S[1], end_to - RESHUFFLE_REST_S[0] + 1e-9, RESHUFFLE_STEP_S):
        for length in np.arange(RESHUFFLE_LEN_S[0], RESHUFFLE_LEN_S[1] + 1e-9, RESHUFFLE_STEP_S * 2):
            t0 = t1 - length
            inside = (times >= t0) & (times < t1)
            if inside.sum() < MIN_ROUND_FRAMES:
                continue
            outside = float(still_cost[~inside].sum())
            p = (times[inside] - t0) / length
            costs = _reshuffle_costs(dets[inside], rest, p) + outside
            order = np.argsort(costs)
            if best_cost is None or costs[order[0]] < best_cost:
                best_cost = float(costs[order[0]])
                margin = float((costs[order[1]] + 1.0) / (costs[order[0]] + 1.0))
                best_fit = ShuffleFit([PERMUTATIONS[int(order[0])]], best_cost, [margin], t0, t1, reshuffle=True)
    return best_fit


_PERM_DEST = np.array(PERMUTATIONS)     # (23, SLOTS): slot s goes to _PERM_DEST[k, s]


def _reshuffle_costs(det, rest, p):
    """Chamfer cost of every arrangement at once: det (F, SLOTS) NaN-padded, p (F,) -> (23,)."""
    rest = np.asarray(rest, np.float64)
    pred = rest[None, None, :] + (rest[_PERM_DEST][:, None, :] - rest[None, None, :]) * np.clip(p, 0, 1)[None, :, None]
    d = np.abs(det[None, :, :, None] - pred[:, :, None, :])            # P, F, K, J
    d = np.where(np.isnan(d), np.inf, d)
    pred_side = np.minimum(d.min(axis=2), CLIP_PX).sum(axis=2)          # P, F
    det_side = np.minimum(d.min(axis=3), CLIP_PX)                       # P, F, K
    det_side = np.where(np.isnan(det)[None], 0.0, det_side).sum(axis=2)
    missing = np.isnan(det).all(axis=1)[None, :]
    per_frame = np.where(missing, CLIP_PX * SLOTS, pred_side + det_side)
    return per_frame.sum(axis=1)


def _fit_n(times, dets, rest, t0, t1, n):
    """Moves and cost for N equal rounds between t0 and t1 (times: (F,), dets: (F, SLOTS) padded)."""
    if t1 - t0 < MIN_SHUFFLE_S * 0.5:
        return None
    dur = (t1 - t0) / n
    moves, margins = [], []
    outside = (times < t0) | (times >= t1)
    total = float(_chamfer_rows(dets[outside], np.repeat(np.asarray(rest)[None, :], outside.sum(), 0)).sum())
    for r in range(n):
        a = t0 + r * dur
        inside = (times >= a) & (times < a + dur)
        if inside.sum() < MIN_ROUND_FRAMES:
            return None                       # a round nobody saw cannot be fitted: not this split
        p = (times[inside] - a) / dur
        costs = np.array([_chamfer_rows(dets[inside], predicted_xs(rest, move, p)).sum() for move in MOVES])
        order = np.argsort(costs)
        moves.append(MOVES[int(order[0])])
        total += float(costs[order[0]])
        margins.append(float((costs[order[1]] + 1.0) / (costs[order[0]] + 1.0)))
    return ShuffleFit(moves, total, margins, t0, t1)


def apply_moves(slot, moves, reshuffle=False):
    """The slot a figure in SLOT ends in after MOVES (swap rounds, or [perm] for a reshuffle)."""
    if reshuffle:
        return int(moves[0][slot])
    for move in moves:
        for a, b in move:
            if slot == a:
                slot = b
                break
            if slot == b:
                slot = a
                break
    return slot


def buttons_active(window_bgr, row=BUTTON_ROW):
    """True while the select buttons are cyan (the answer window), grey otherwise."""
    y0, y1 = row
    hsv = cv2.cvtColor(window_bgr[y0:y1, BUTTON_MARGIN:window_bgr.shape[1] - BUTTON_MARGIN], cv2.COLOR_BGR2HSV)
    cyan = ((hsv[..., 0] >= 80) & (hsv[..., 0] <= 105) & (hsv[..., 1] >= 100) & (hsv[..., 2] >= 120))
    return float(cyan.mean()) >= BUTTON_ACTIVE


def _masked_score(region, bgra):
    """Best masked TM_CCORR_NORMED of a sprite (BGRA) in a region (-1 if it does not fit)."""
    tpl = np.ascontiguousarray(bgra[..., :3])
    if region.shape[0] < tpl.shape[0] or region.shape[1] < tpl.shape[1]:
        return -1.0
    mask = cv2.merge([bgra[..., 3]] * 3)
    result = cv2.matchTemplate(region, tpl, cv2.TM_CCORR_NORMED, mask=mask)
    result[~np.isfinite(result)] = 0
    return float(result.max())


class RevealReader:
    """Which slot is the made-up Violetta's before the shuffles start.

    Two cues, added up over frames:
    * the orange arrow of the emphasis ring (gameEffect/emphasis) above her:
      real KMS footage 234-355 orange px over her slot against 0-49 elsewhere,
      and a cursor over her face does not hide it;
    * her face: masked match of the made-up sprite (npcSpecial) minus the plain
      one (simulator +0.003 vs -0.019; a cursor over the face can flip it).
    The arrow decides when it clearly dominates, the face otherwise.
    """

    def __init__(self, special_bgra, plain_bgra, strip=REVEAL_STRIP):
        self.special, self.plain, self.strip = special_bgra, plain_bgra, strip
        self.totals = np.zeros(SLOTS)
        self.arrow = np.zeros(SLOTS)
        self.frames = 0

    def update(self, window_bgr, slot_xs):
        y0, y1 = self.strip
        if len(slot_xs) != SLOTS:
            return
        a0, a1 = ARROW_ROWS
        hsv = cv2.cvtColor(window_bgr[a0:a1], cv2.COLOR_BGR2HSV)
        orange = (hsv[..., 0] >= 5) & (hsv[..., 0] <= 20) & (hsv[..., 1] >= 150) & (hsv[..., 2] >= 150)
        for i, x in enumerate(slot_xs):
            region = window_bgr[y0:y1, max(0, int(x) - REVEAL_HALF):int(x) + REVEAL_HALF]
            self.totals[i] += _masked_score(region, self.special) - _masked_score(region, self.plain)
            self.arrow[i] += float(orange[:, max(0, int(x) - ARROW_HALF):int(x) + ARROW_HALF].sum())
        self.frames += 1

    def slot(self):
        """The slot read so far, or None before any frame."""
        if self.frames == 0:
            return None
        order = np.argsort(self.arrow)[::-1]
        if self.arrow[order[0]] >= ARROW_DOMINANCE * max(self.arrow[order[1]], 1.0):
            return int(order[0])
        return int(np.argmax(self.totals))


def window_present(window_bgr, frame_bgra):
    """True if the crop still shows the Violetta window: its frame sprite matched in place."""
    if window_bgr.shape[0] < frame_bgra.shape[0] or window_bgr.shape[1] < frame_bgra.shape[1]:
        return False
    region = window_bgr[:frame_bgra.shape[0], :frame_bgra.shape[1]]
    opaque = frame_bgra[..., 3] > 200
    if not opaque.any():
        return True
    diff = np.abs(region.astype(np.int16) - frame_bgra[..., :3].astype(np.int16)).mean(axis=2)
    return float((diff[opaque] < FRAME_DIFF).mean()) >= FRAME_MATCH


@dataclass
class TurnResult:
    turn: int
    slot: int
    moves: list
    margin: float


class ViolettaTracker:
    """The target's slot, turn by turn. Feed window crops in time order.

    The game draws the select buttons cyan only while it takes the answer, so
    a turn's shuffle is everything between two answer windows: when the
    buttons turn cyan, the frames since the last answer window are fitted and
    the target's slot moved accordingly. Rest positions are re-measured from
    the still frames of every answer window.
    """

    def __init__(self, finder, start_slot=None, reveal=None, frame_sprite=None):
        self.finder = finder
        self.frame_sprite = frame_sprite  # the window's frame (back1, BGRA): frames without it are skipped
        self.slot = start_slot
        self.reveal = reveal            # RevealReader: reads the start slot when start_slot is None
        self.rest = None
        self.turn = 0
        self.results = []
        self._frames = []          # (t, xs) since the last answer window
        self._answer_xs = []       # xs seen in the current answer window
        self._active = False
        self._last_grey_t = None
        self._cyan_streak = 0
        self._moving_streak = 0
        self._reveal_open = True          # read the reveal until the figures start moving
        self._rest_samples = []

    def update(self, window_bgr, t):
        """One frame; returns a TurnResult when an answer window opens, else None."""
        if self.frame_sprite is not None and not window_present(window_bgr, self.frame_sprite):
            return None                     # the window has gone (e.g. the "passed" dialog's cyan OK)
        xs = self.finder.xs(window_bgr)
        self._cyan_streak = self._cyan_streak + 1 if buttons_active(window_bgr) else 0
        active = self._cyan_streak >= CYAN_FRAMES        # one cyan frame (a particle) is not the answer
        if active and not self._active:
            self._active = True
            return self._close_shuffle(t)
        if active:
            if len(xs) == SLOTS:
                self._answer_xs.append(xs)
            return None
        if self._active:                     # the answer window just closed
            self._active = False
            self._refresh_rest()
        if self.rest is None and len(xs) == SLOTS:
            self._rest_samples.append(xs)
            if len(self._rest_samples) >= REST_SAMPLES:
                self.rest = [float(v) for v in np.median(np.array(self._rest_samples), axis=0)]
        if self.rest is not None:
            self._moving_streak = 0 if _still(xs, self.rest) else self._moving_streak + 1
            if self._moving_streak >= MOTION_RUN:
                self._reveal_open = False                    # the first shuffle has started
        if self.turn == 0 and self.slot is None and self.reveal is not None and self._reveal_open:
            self.reveal.update(window_bgr, SLOT_CENTRES)   # before the first shuffle: read the reveal
        self._frames.append((t, xs))
        self._last_grey_t = t
        return None

    def _refresh_rest(self):
        if self._answer_xs:
            self.rest = [float(v) for v in np.median(np.array(self._answer_xs), axis=0)]
        self._answer_xs = []

    def _close_shuffle(self, cyan_t):
        frames, self._frames = self._frames, []
        frames = [f for f in frames if f[0] >= cyan_t - FIT_WINDOW_S]   # the shuffle and its rest only
        if self.rest is None or not frames:
            return None
        times = [t for t, _ in frames]
        span = _motion_span(times, [not _still(xs, self.rest) for _, xs in frames])
        if span is None:
            return None
        end_from = self._last_grey_t if self._last_grey_t is not None else times[-1]
        fit = fit_shuffle(times, [xs for _, xs in frames], self.rest, end_from, cyan_t,
                          first_motion=times[span[0]])
        if fit is None:
            return None
        if self.slot is None and self.reveal is not None:
            self.slot = self.reveal.slot()
        if self.slot is not None:
            self.slot = apply_moves(self.slot, fit.moves, fit.reshuffle)
        result = TurnResult(self.turn, self.slot, fit.moves, min(fit.margins))
        self.turn += 1
        self.results.append(result)
        return result


def _motion_span(times, moving, run=MOTION_RUN, gap_s=MOTION_GAP_S):
    """(first, last) index of the shuffle: the last block of sustained motion before the answer.

    Runs of RUN moving frames in a row, merged when less than GAP_S apart. The
    shuffle ends right before the buttons turn cyan, so the last block is it;
    earlier blocks are detection noise in the gap between turns.
    """
    runs, i = [], 0
    while i < len(moving):
        if not moving[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(moving) and moving[j + 1]:
            j += 1
        if j - i + 1 >= run:
            runs.append([i, j])
        i = j + 1
    if not runs:
        return None
    block = runs[-1]
    for start, end in reversed(runs[:-1]):
        if times[block[0]] - times[end] >= gap_s:
            break
        block[0] = start
    return block[0], block[1]


def _still(xs, rest):
    return len(xs) == SLOTS and all(min(abs(x - r) for r in rest) <= STILL_PX for x in xs)


class NetFinder:
    """x (window px) of up to 4 figures: the figure network's heatmap peaks."""

    def __init__(self, path=NET_PATH):
        self.net = cv2.dnn.readNetFromONNX(path)

    def xs(self, window_bgr, n=SLOTS):
        """Sorted x of up to n figures in a 441x318 window crop."""
        y0, y1 = NET_STRIP_Y
        strip = cv2.resize(window_bgr[y0:y1, :NET_WIDTH], None, fx=NET_SCALE, fy=NET_SCALE,
                           interpolation=cv2.INTER_AREA)
        blob = np.ascontiguousarray(strip.transpose(2, 0, 1), np.float32)[None] / 255.0
        self.net.setInput(blob)
        logits = self.net.forward()[0]
        return net_peaks(1.0 / (1.0 + np.exp(-logits)), n=n)


def net_peaks(prob, min_p=PEAK_MIN, sep=PEAK_SEP_BINS, n=SLOTS):
    """Window x of up to n peaks in a probability profile (one bin per BIN_PX), sub-bin refined."""
    work, out = prob.copy(), []
    for _ in range(n):
        i = int(np.argmax(work))
        if work[i] < min_p:
            break
        offset = 0.0
        if 0 < i < len(prob) - 1:
            a, b, c = prob[i - 1], prob[i], prob[i + 1]
            denom = a - 2 * b + c
            if denom < 0:
                offset = 0.5 * (a - c) / denom
        out.append((i + offset + 0.5) * BIN_PX)
        work[max(0, i - sep):i + sep + 1] = 0
    return sorted(out)


def load_sprite(path):
    """BGRA sprite (None if missing)."""
    return cv2.imread(path, cv2.IMREAD_UNCHANGED)
