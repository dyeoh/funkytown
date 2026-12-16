"""Violetta Lie Detector: which slot the made-up Violetta ends in, turn after turn.

Ported from the research repo (bubut lie_detector/violetta_msea_net3.py and
violetta_msea_rounds.py, same author). MapleSEA's shuffle is a ~4.4 s
choreography: the figures turn their backs, go to their own depth (small at
the back, big in front), walk in a straight line to their new slot and settle.

* Figures: a small CNN (assets/detection/lie_detector/violetta_msea_net3.onnx,
  run with cv2.dnn) sees frames t-2, t-1, t and gives a heatmap of figure
  centres with size. net3 is net2 retrained on labelled real shuffle frames
  and on a simulator that follows the real choreography: in the real rounds
  it finds four figures in 93% of the shuffle frames (net2: 48%).
* Turns: the game draws the select buttons cyan only while it takes the
  answer. When they turn cyan the shuffle since the last answer window is
  decided by one global fit (violetta_fit, see pin_shuffle).
* Start slot: the emphasis ring's orange arrow over her (a cursor over her
  face does not hide it), else the made-up face (npcSpecial) against the plain one.

Results (2026-12-10): the three recorded real rounds replayed, 12 of 12 turns
as the game had them, lowest margin 54. Among them the turn that failed live
on Maple (2026-12-09 18:25), which the detector never saw in training.
"""

import os
from dataclasses import dataclass
from itertools import permutations

import cv2
import numpy as np

from src.detection import violetta_fit

ASSETS = os.path.join(os.path.dirname(__file__), '..', '..', 'assets')
NET_PATH = os.path.join(ASSETS, 'detection', 'lie_detector', 'violetta_msea_net3.onnx')
SPECIAL_PATH = os.path.join(ASSETS, 'game', 'ui.violetta.special.png')   # UIWindow7.img/lieDetector/npcSpecial/stand/0
PLAIN_PATH = os.path.join(ASSETS, 'game', 'ui.violetta.plain.png')       # .../npc/stand/0
FRAME_PATH = os.path.join(ASSETS, 'game', 'ui.violetta.frame.png')       # .../back1 (the window, 441x318)

WINDOW_W, WINDOW_H = 441, 318     # the window (back1) at the client's 1:1 scale

SLOTS = 4
SLOT_CENTRES = (60, 164, 268, 372)   # figure centres at rest, window px (back layout: slots 104 apart)
REST_Y = 168.0                       # figure centre height at rest
BUTTON_ROW = (260, 300)     # select buttons, window px
BUTTON_MARGIN = 10
BUTTON_ACTIVE = 0.4         # share of the button row that is cyan: the answer window (0.79 vs 0)
CYAN_FRAMES = 2             # cyan buttons this many frames in a row: the answer window
FRAME_DIFF = 40             # per-pixel colour difference that still counts as the window frame
FRAME_MATCH = 0.5           # share of the frame's opaque pixels that must match
REVEAL_STRIP = (120, 260)   # rows searched for the made-up / plain faces
REVEAL_HALF = 65            # px either side of a slot
ARROW_ROWS = (80, 135)      # where the emphasis ring's orange arrow is drawn above a figure
ARROW_HALF = 40
ARROW_DOMINANCE = 2.5       # the arrow decides when its slot has this many times the next one's
STILL_PX = 10               # every figure within this of a slot: still
MOTION_RUN = 3              # moving frames in a row: the first shuffle has started (reveal over)
STILL_Y_PX = 25             # a figure further than this from the rest height is off its slot

# figure network (bubut lie_detector/violetta_msea_net3.py): frames t-2, t-1, t -> centre heatmap
NET_STACK = 3
NET_STRIP_Y = (62, 262)
NET_WIDTH = 440
NET_SCALE = 0.5
NET_CELL_PX = 4
PEAK_MIN = 0.2
PEAK_NMS = 5                # cells
MAX_FIGURES = 6
STACK_GAP_S = 0.15          # frames further apart than this do not share the 3-frame input (trained at ~19 fps)

# pinned tracking (bubut lie_detector/eval_violetta_pinned.py, solvers/violetta_msea.py)
FIT_WINDOW_S = 6.5          # frames before the answer window that belong to its shuffle (~4.4 s + rest)
SETTLE_S = 0.3              # after an answer window closes the figures still rest this long
MIN_SHUFFLE_S = 2.5         # a shorter buffer is no shuffle (a one-frame cyan flicker): ignored
MAX_TURN_GAP_S = 8.0        # answer windows further apart than this: one was missed, her slot is lost
MOTION_PAD_S = 0.3          # rest kept either side of the motion when pinning a shuffle
DEFAULT_DT_S = 0.05
MIN_VEL_DT_S = 0.02         # two frames closer than this: no velocity from their difference
POS_SIGMA_PX = 10.0         # match tolerance at zero time gap
SPEED_PX_S = 260.0          # added tolerance per second since the last frame
LOG_SCALE_SIGMA = 0.18
LOG_SCALE_SIGMA_S = 1.5
GATE = 3.0                  # normalised distance beyond which a track does not take a detection
UNMATCHED_COST = GATE       # cost of leaving a track unmatched
VEL_SMOOTH = 0.5
COAST_DAMP = 0.85           # velocity kept per coasting frame
MIN_SCORE = 0.15
MAX_SPEED = 350.0           # px/s: a bad match must not fling a track off the stage
MAX_LS_SPEED = 1.5          # log scale / s
STAGE_X = (15.0, 426.0)
STAGE_Y = (100.0, 250.0)
LS_RANGE = (float(np.log(0.35)), float(np.log(1.7)))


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
    moves: list              # [mapping]: the figure in start slot s ends in slot mapping[s]
    margin: float            # 2nd best pairing cost - best (px): low = unsure


class MseaFinder:
    """Figures (x, y, scale, score) in window px from the last NET_STACK window crops.

    Feed every crop in time order: the network sees frames t-2, t-1, t, so the
    walking translucent figures stand out from the colour-flipping cones.
    """

    def __init__(self, path=NET_PATH):
        self.net = cv2.dnn.readNetFromONNX(path)
        self._recent = []
        self._last_t = None

    def figures(self, window_bgr, t=None):
        """Figures in this crop; T (s) restarts the frame stack after a capture gap."""
        if t is not None and self._last_t is not None and abs(t - self._last_t) > STACK_GAP_S:
            self._recent = []                        # do not mix frames across a stall
        self._last_t = t
        y0, y1 = NET_STRIP_Y
        strip = cv2.resize(window_bgr[y0:y1, :NET_WIDTH], None, fx=NET_SCALE, fy=NET_SCALE,
                           interpolation=cv2.INTER_AREA)
        self._recent = (self._recent + [strip.transpose(2, 0, 1)])[-NET_STACK:]
        stack = [self._recent[0]] * (NET_STACK - len(self._recent)) + self._recent
        blob = np.ascontiguousarray(np.concatenate(stack), np.float32)[None] / 255.0
        self.net.setInput(blob)
        return decode(self.net.forward()[0])


def decode(maps, min_p=PEAK_MIN):
    """(4, H, W) network output -> [(x, y, scale, score)] window px, strongest first."""
    prob = 1.0 / (1.0 + np.exp(-maps[0]))
    peak = (prob == cv2.dilate(prob, np.ones((PEAK_NMS, PEAK_NMS), np.uint8))) & (prob >= min_p)
    ys, xs = np.nonzero(peak)
    out = []
    for i in np.argsort(-prob[ys, xs])[:MAX_FIGURES]:
        y, x = ys[i], xs[i]
        cx = (x + 0.5 + maps[1, y, x]) * NET_CELL_PX
        cy = (y + 0.5 + maps[2, y, x]) * NET_CELL_PX + NET_STRIP_Y[0]
        out.append((float(cx), float(cy), float(np.exp(maps[3, y, x])), float(prob[y, x])))
    return out


@dataclass
class _Track:
    x: float
    y: float
    ls: float = 0.0          # log scale
    vx: float = 0.0
    vy: float = 0.0
    vls: float = 0.0


_PERMS = {}


def _perms(n_options):
    if n_options not in _PERMS:
        _PERMS[n_options] = np.array(list(permutations(range(n_options), SLOTS)), np.int64)
    return _PERMS[n_options]


def _assign(preds, dets, dt):
    """Track index -> detection index or None: the cheapest gated one-to-one matching."""
    sigma = POS_SIGMA_PX + SPEED_PX_S * dt
    sig_ls = LOG_SCALE_SIGMA + LOG_SCALE_SIGMA_S * dt
    p = np.asarray(preds, np.float64)[:, None, :]
    d = np.asarray(dets, np.float64).reshape(-1, 3)[None, :, :]
    dist = np.sqrt(((p[..., 0] - d[..., 0]) / sigma) ** 2 + ((p[..., 1] - d[..., 1]) / sigma) ** 2
                   + ((p[..., 2] - d[..., 2]) / sig_ls) ** 2)
    dist = np.where(dist <= GATE, dist, np.inf)
    cost = np.concatenate([dist, np.full((SLOTS, SLOTS), UNMATCHED_COST)], axis=1)
    perms = _perms(cost.shape[1])
    totals = cost[np.arange(SLOTS)[None, :], perms].sum(axis=1)
    best = perms[int(np.argmin(totals))]
    return [int(j) if j < len(dets) else None for j in best]


def track_from_rest(frames):
    """Four tracks started at the rest slots, run over FRAMES [(t, figs)]: positions per frame."""
    tracks = [_Track(float(x), REST_Y) for x in SLOT_CENTRES]
    last_t, out = None, []
    for t, figs in frames:
        dt = DEFAULT_DT_S if last_t is None else max(1e-3, abs(t - last_t))
        last_t = t
        dets = [(x, y, float(np.log(max(s, 1e-3)))) for x, y, s, score in figs if score >= MIN_SCORE]
        preds = [(tr.x + tr.vx * dt, tr.y + tr.vy * dt, tr.ls + tr.vls * dt) for tr in tracks]
        for tr, pred, j in zip(tracks, preds, _assign(preds, dets, dt)):
            _step(tr, pred, None if j is None else dets[j], dt)
        out.append([(tr.x, tr.y) for tr in tracks])
    return out


def _step(tr, pred, det, dt):
    """Move a track to its detection (or coast on its prediction), kept on the stage."""
    if det is None:
        damp = COAST_DAMP ** (dt / DEFAULT_DT_S)          # per time, not per frame
        tr.x, tr.y, tr.ls = pred
        tr.vx, tr.vy, tr.vls = tr.vx * damp, tr.vy * damp, tr.vls * damp
    else:
        if dt >= MIN_VEL_DT_S:
            tr.vx = VEL_SMOOTH * (det[0] - tr.x) / dt + (1 - VEL_SMOOTH) * tr.vx
            tr.vy = VEL_SMOOTH * (det[1] - tr.y) / dt + (1 - VEL_SMOOTH) * tr.vy
            tr.vls = VEL_SMOOTH * (det[2] - tr.ls) / dt + (1 - VEL_SMOOTH) * tr.vls
        tr.x, tr.y, tr.ls = det
    speed = float(np.hypot(tr.vx, tr.vy))
    if speed > MAX_SPEED:
        tr.vx, tr.vy = tr.vx * MAX_SPEED / speed, tr.vy * MAX_SPEED / speed
    tr.vls = float(np.clip(tr.vls, -MAX_LS_SPEED, MAX_LS_SPEED))
    tr.x = float(np.clip(tr.x, *STAGE_X))
    tr.y = float(np.clip(tr.y, *STAGE_Y))
    tr.ls = float(np.clip(tr.ls, *LS_RANGE))


MARGIN_CAP = 999.0          # a mapping with no rival at all still gets a finite margin (it goes into JSON)


def pin_shuffle(frames):
    """(mapping, margin) for one shuffle: the figure in start slot s ends in slot mapping[s].

    Decided by one global fit of the whole shuffle (violetta_fit: tracklets
    joined into four straight walks from the start slots to the end slots).
    The two greedy passes it replaced (pin_two_pass) answer only if the fit
    finds no mapping or fails: on 2026-12-09 they disagreed with each other at
    a merge and the wrong one won. A low margin is no reason to go back to
    them: in 300 simulated shuffles they were right no more often than the fit
    where its margin was under 5 (1 of 3 each) and less often everywhere else
    (86% against 97% overall). Margin: cost of the 2nd best mapping - best (px).
    """
    try:
        fit = violetta_fit.fit_moves(_motion_only(frames), SLOT_CENTRES, REST_Y)
    except Exception as e:      # the answer window is open: any answer beats none
        print(f'[Violetta] global fit failed ({e}): two-pass pinning instead')
        fit = None
    if fit is None:
        return pin_two_pass(frames)
    margin = float(min(fit.margin, MARGIN_CAP))
    print(f'[Violetta] fit: {fit.mapping} (cost {fit.cost:.0f}, margin {margin:.0f}, '
          f'{len(fit.fits)} move(s): {[move.mapping for move in fit.fits]}, '
          f'{sum(len(move.tracklets) for move in fit.fits)} tracklets, '
          f'{sum(len(move.shared) for move in fit.fits)} shared)')
    return fit.mapping, margin


def pin_two_pass(frames):
    """(mapping, margin) from a forward and a backward greedy pass (the method before the global fit).

    The tracks run forwards from the start slots and backwards (time reversed)
    from the end slots; the mapping is the pairing of forward and backward
    tracks that agree best, weighted towards mid-shuffle where both have
    travelled equally far. Margin = 2nd best cost - best (px per frame).
    """
    frames = _motion_only(frames)
    n = len(frames)
    fwd = np.array(track_from_rest(frames))                        # (n, SLOTS, 2)
    bwd = np.array(track_from_rest(frames[::-1]))[::-1]
    times = np.array([t for t, _ in frames], np.float64)
    span = max(times[-1] - times[0], 1e-6)
    w = (times - times[0]) / span                                  # by time: frame drops do not shift it
    mix = 2.0 * np.minimum(w, 1.0 - w)                             # (n,)
    dist = np.linalg.norm(fwd[:, :, None, :] - bwd[:, None, :, :], axis=3)   # (n, i fwd, j bwd)
    pair = (mix[:, None, None] * dist).sum(axis=0) / max(n, 1)     # (SLOTS, SLOTS)
    perms = _perms(SLOTS)
    costs = pair[np.arange(SLOTS)[None, :], perms].sum(axis=1)
    order = np.argsort(costs)
    return [int(v) for v in perms[order[0]]], float(costs[order[1]] - costs[order[0]])


def _motion_only(frames):
    """FRAMES trimmed to the motion plus MOTION_PAD_S of rest either side (all of them if none moved)."""
    moving = [i for i, (t, figs) in enumerate(frames) if _off_slot(figs)]
    if not moving:
        return frames
    t0 = frames[moving[0]][0] - MOTION_PAD_S
    t1 = frames[moving[-1]][0] + MOTION_PAD_S
    return [f for f in frames if t0 <= f[0] <= t1]


class ViolettaTracker:
    """The target's slot, turn by turn. Feed window crops in time order.

    MapleSEA's shuffle is a ~4.4 s choreography (the figures walk, split into a
    small back row and a big front row, cross, and settle back in the slots).
    The game draws the select buttons cyan only while it takes the answer, so a
    turn's shuffle is everything between two answer windows. Each frame's
    figures are buffered; when the buttons turn cyan the buffered shuffle is
    tracked forwards and backwards between the rest slots (pin_shuffle) and her
    slot follows the mapping.
    """

    def __init__(self, finder, start_slot=None, reveal=None, frame_sprite=None):
        self.finder = finder
        self.frame_sprite = frame_sprite  # the window's frame (back1, BGRA): frames without it are skipped
        self.slot = start_slot
        self.reveal = reveal            # RevealReader: reads the start slot when start_slot is None
        self.turn = 0
        self.results = []
        self._frames = []               # (t, figures) since the last answer window
        self._active = False
        self._closed_t = None           # when the last answer window closed
        self._cyan_streak = 0
        self._moving_streak = 0
        self._reveal_open = True        # read the reveal until the figures start moving

    def update(self, window_bgr, t):
        """One frame; returns a TurnResult when an answer window opens, else None."""
        if self.frame_sprite is not None and not window_present(window_bgr, self.frame_sprite):
            return None                     # the window has gone (e.g. the "passed" dialog's cyan OK)
        figs = self.finder.figures(window_bgr, t)       # every frame: the network needs consecutive ones
        self._cyan_streak = self._cyan_streak + 1 if buttons_active(window_bgr) else 0
        active = self._cyan_streak >= CYAN_FRAMES        # one cyan frame (a particle) is not the answer
        if active and not self._active:
            self._active = True
            return self._close_shuffle(t)
        if active:
            return None
        if self._active:                     # the answer window just closed
            self._active = False
            self._closed_t = t
        self._moving_streak = self._moving_streak + 1 if _off_slot(figs) else 0
        if self._moving_streak >= MOTION_RUN:
            self._reveal_open = False                        # the first shuffle has started
        if self.turn == 0 and self.slot is None and self.reveal is not None and self._reveal_open:
            self.reveal.update(window_bgr, SLOT_CENTRES)   # before the first shuffle: read the reveal
        if self._closed_t is None or t >= self._closed_t + SETTLE_S:
            self._frames.append((t, figs))
        return None

    def _close_shuffle(self, cyan_t):
        frames, self._frames = self._frames, []
        frames = [f for f in frames if f[0] >= cyan_t - FIT_WINDOW_S]
        if not frames or frames[-1][0] - frames[0][0] < MIN_SHUFFLE_S:
            return None                     # no shuffle before this cyan (a flicker): not a turn
        mapping, margin = pin_shuffle(frames)
        if self.slot is None and self.reveal is not None and self.turn == 0:
            self.slot = self.reveal.slot()
        if self.turn > 0 and self._closed_t is not None and cyan_t - self._closed_t > MAX_TURN_GAP_S:
            print(f'[Violetta] {cyan_t - self._closed_t:.1f} s since the last answer: a turn was missed')
            self.slot = None                # her slot is lost: never click a stale guess
        if self.slot is not None:
            self.slot = mapping[self.slot]
        result = TurnResult(self.turn, self.slot, [mapping], margin)
        self.turn += 1
        self.results.append(result)
        return result


def _off_slot(figs):
    """True if a found figure stands away from every rest slot (missing or extra peaks alone are not motion)."""
    for x, y, s, score in figs:
        if score < MIN_SCORE:
            continue
        if min(abs(x - c) for c in SLOT_CENTRES) > STILL_PX or abs(y - REST_Y) > STILL_Y_PX:
            return True
    return False


def load_sprite(path):
    """BGRA sprite (None if missing)."""
    return cv2.imread(path, cv2.IMREAD_UNCHANGED)
