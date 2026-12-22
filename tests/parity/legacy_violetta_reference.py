# ruff: noqa: E402, E501, F811 (verbatim legacy lines, two modules in one file)
"""Frozen copy of the legacy Violetta fit and tracker, for parity tests and the live check only.

Copied verbatim from ``develop`` @ 7e2df198, the base of this port: ``src/detection/violetta_fit.py``
(the global fit of a shuffle), then ``src/detection/violetta_tracker.py`` (the figure network, the
buttons, the reveal, the turns). The legacy copies were reduced to adapters over
``maple_solver.violetta`` (ADR-0009); this file keeps what they did, so ``test_violetta_parity.py``
can go on comparing the new code with it. Do not edit it and do not import it outside
``tests/parity`` and ``tests/live``.

Verbatim, except the lines marked ``# reference:``: the tracker imported the fit, which is the first
part of this file. Both parts define ``SLOTS`` and ``MIN_SCORE``, with the same values. The network
and the sprites are read by the same paths as legacy: this file sits as deep in the repository as
``src/detection``.
"""

import sys  # reference: for the line that stands in for the tracker's import of the fit

# --- src/detection/violetta_fit.py ----------------------------------------------------------------

"""One global fit of a Violetta shuffle: which start slot ends in which slot.

The four figures look alike, start in the four slots and end in them. The
detector gives (x, y, size, score) per frame, misses figures and reports two
that stand together as one. The old pinning ran one greedy tracker forwards
and one backwards and compared them; each made its own choice at a merge and
the two could disagree (Maple 2026-12-09, the failed round's last turn).

Here the shuffle is decided once:

* Tracklets: chains of detections that follow each other without doubt. A
  chain ends where two figures come within reach of one detection (a merge),
  where one figure has two detections within reach (a split), or where the
  best frame-to-frame pairing is not clearly better than the swapped one.
* Paths: every start slot is joined to every end slot by its K cheapest
  chains of tracklets. A link costs the time it leaves unobserved, how badly
  a steady walk from one tracklet's end misses the next one's start, and the
  change of speed and size across it.
* The walk: in every recorded shuffle (11 known turns, 2026-12-09) a figure
  that changes slot walks in a straight line in x from its slot to the new
  one, in 1.65-2.72 s, so one going two slots walks twice as fast as one
  going one slot; a figure that keeps its slot steps aside by 33 px at most.
  A path from slot a to slot b pays for every detection of its tracklets
  that lies off the best such walk.
* Mapping: for each of the 24 mappings, the cheapest choice of one path per
  figure, with a price for confident detections nobody explains and for two
  figures riding the same tracklet. A figure that rides a shared tracklet
  also pays for the change of speed from before it to after it: a walker
  keeps walking the same way after a pause.

* Two moves: in some shuffles the figures change slots, stand in the slots for
  about a second and change slots again (6 of 56 known ones; Maple failed
  a round on one on 2026-12-16). One straight walk cannot explain that, so
  ``fit_moves`` also cuts the shuffle where all four stand still in the slots,
  fits each move on its own and joins the mappings, and takes that answer
  where it explains the detections better.

``fit_shuffle`` fits one move, ``fit_moves`` a whole shuffle. Both return the
mapping and the margin to the next best mapping (px, low = unsure).
"""

import math
from dataclasses import dataclass, field
from itertools import permutations

import numpy as np

SLOTS = 4
MIN_SCORE = 0.15

# tracklets
LINK_PX = 12.0                # reach of a link between frames at zero time gap
LINK_PX_S = 150.0             # added reach per second since the tracklet's last detection
LINK_SIZE = 0.5               # log-size jump a link may have
SIZE_PX = 20.0                # px that one unit of log size counts for when pairing
SWAP_MARGIN_PX = 8.0          # the best pairing must beat the swapped one by this much
BRIDGE_S = 0.12               # a tracklet survives this long without a detection (~3 frames)
VEL_POINTS = 6                # detections used for a tracklet's speed at either end
MIN_VEL_S = 0.05              # a shorter stretch gives no speed

# links between tracklets
GAP_MAX_S = 1.6               # longest stretch a figure may go unobserved
REACH_PX = 25.0
REACH_PX_S = 350.0            # a figure walks at most this fast
GAP_COST_S = 30.0             # px per second unobserved
VEL_COST_S = 0.1              # px per px/s of speed change across a link
SIZE_COST = 40.0              # px per unit of log size across a link: front row to back row is ~0.9
REST_DT_S = 0.05              # the slots are taken to be occupied this long before / after the frames

# the walk from slot to slot (measured on the 11 known real shuffles)
WALK_S = (1.4, 3.1)           # a walk takes this long (1.65-2.72 s measured)
WALK_S_SPLIT = (0.8, 3.1)     # the same where a shuffle has two moves: those walks take ~1.1 s
WALK_STEP_S = 0.1             # grid step for a walk's start and its length
WALK_FREE_PX = 8.0            # a detection this near its figure's walk costs nothing
WALK_CAP_PX = 40.0            # no detection costs more than this
STAY_FREE_PX = 40.0           # a figure that keeps its slot may step aside this far (33 px measured)
WALK_COST = 3.0               # px of cost per px off the walk, per second of detections

# choosing the paths
K_PATHS = 10                  # cheapest paths kept per start slot and end slot
MAX_TRACKLETS = 90            # more than this (real shuffles: 12-47): the weakest are dropped to stay in time
UNUSED_COST_S = 100.0         # px per second of confident detections left unexplained
SHARE_COST_S = 15.0           # px per second two figures ride one tracklet (cheaper than a gap)
MOMENTUM_COST_S = 0.1         # px per px/s between a figure's speed before and after a shared tracklet
FRAME_S = 1.0 / 27.0          # nominal frame period, for weights per detection

# a rest between two moves: every slot holds a figure that stands still
REST_PX = 17.0                # a resting figure is this near its slot
REST_SCORE = 0.3              # and detected at least this well
REST_S = 0.28                 # window in which the four must stand still (the rests measured last ~1.1 s)
REST_SPAN_S = 0.18            # a slot's figure is seen over this much of the window
REST_DETECTIONS = 3           # and this often: 30% missing detections leave 5 or 6 of 8
REST_DRIFT_PX = 12.0          # and moves no further than this (a walker: 25 px and more)
MOVED_S = 0.5                 # on either side of it a slot is empty this long: a move, not more of the same rest
MOVE_MIN_S = 0.9              # a rest nearer the shuffle's start or end than this is not between two moves
SPLIT_COST = 25.0             # px: a cut must explain the shuffle this much better than one move does


@dataclass
class Tracklet:
    times: list = field(default_factory=list)
    points: list = field(default_factory=list)       # (x, y, log size)
    scores: list = field(default_factory=list)
    t0: float = 0.0
    t1: float = 0.0
    p0: tuple = (0.0, 0.0)
    p1: tuple = (0.0, 0.0)
    v0: tuple | None = None                           # px/s at the start, None if too short
    v1: tuple | None = None
    size0: float = 0.0                                # log size at the start (it changes depth on the way)
    size1: float = 0.0
    weight: float = 0.0                               # seconds of confident detection

    def add(self, t, det):
        self.times.append(t)
        self.points.append(det[:3])
        self.scores.append(det[3])

    def close(self):
        pts = np.asarray(self.points, np.float64)
        ts = np.asarray(self.times, np.float64)
        self.t0, self.t1 = float(ts[0]), float(ts[-1])
        self.p0, self.p1 = (float(pts[0, 0]), float(pts[0, 1])), (float(pts[-1, 0]), float(pts[-1, 1]))
        self.v0 = _slope(ts[:VEL_POINTS], pts[:VEL_POINTS, :2])
        self.v1 = _slope(ts[-VEL_POINTS:], pts[-VEL_POINTS:, :2])
        self.size0 = float(np.median(pts[:VEL_POINTS, 2]))
        self.size1 = float(np.median(pts[-VEL_POINTS:, 2]))
        self.weight = float(np.sum(self.scores)) * FRAME_S
        return self

    def predict(self, t):
        """Where the tracklet's tip would be at time T."""
        tip = self.points[-1]
        recent = np.asarray(self.points[-VEL_POINTS:])[:, :2]
        velocity = _slope(np.asarray(self.times[-VEL_POINTS:]), recent)
        if velocity is None:
            return tip[0], tip[1]
        dt = t - self.times[-1]
        return tip[0] + velocity[0] * dt, tip[1] + velocity[1] * dt


def _slope(ts, pts):
    """Least-squares velocity (px/s) of points over times, None if the stretch is too short."""
    if len(ts) < 2 or ts[-1] - ts[0] < MIN_VEL_S:
        return None
    centred = ts - ts.mean()
    denom = float((centred ** 2).sum())
    return (float((centred * (pts[:, 0] - pts[:, 0].mean())).sum() / denom),
            float((centred * (pts[:, 1] - pts[:, 1].mean())).sum() / denom))


# --- tracklets ---------------------------------------------------------------------


def build_tracklets(frames):
    """Tracklets from FRAMES [(t, [(x, y, size, score)])]: detections chained while there is no doubt."""
    open_, done = [], []
    for t, figs in frames:
        dets = [(x, y, float(np.log(max(s, 1e-3))), score) for x, y, s, score in figs if score >= MIN_SCORE]
        links, broken = _links(open_, dets, t)
        survivors = []
        for index, tracklet in enumerate(open_):
            if index in links:
                tracklet.add(t, dets[links[index]])
                survivors.append(tracklet)
            elif index in broken or t - tracklet.times[-1] > BRIDGE_S:
                done.append(tracklet)
            else:
                survivors.append(tracklet)
        taken = set(links.values())
        for j, det in enumerate(dets):
            if j not in taken:
                fresh = Tracklet()
                fresh.add(t, det)
                survivors.append(fresh)
        open_ = survivors
    return sorted((tr.close() for tr in done + open_), key=lambda tr: (tr.t0, tr.p0[0]))


def _links(open_, dets, t):
    """({tracklet index: detection index}, tracklets to end now) for one frame.

    The cheapest one-to-one pairing within reach, minus every pair that is in
    doubt: another tracklet could as well take the detection (a merge), the
    tracklet could as well take another detection (a split), or swapping two
    pairs costs nearly the same.
    """
    if not open_ or not dets:
        return {}, set()
    cost = np.full((len(open_), len(dets)), np.inf)
    for i, tracklet in enumerate(open_):
        px, py = tracklet.predict(t)
        reach = LINK_PX + LINK_PX_S * (t - tracklet.times[-1])
        for j, det in enumerate(dets):
            away = float(np.hypot(det[0] - px, det[1] - py))
            size_jump = abs(det[2] - tracklet.points[-1][2])
            if away <= reach and size_jump <= LINK_SIZE:
                cost[i, j] = away + SIZE_PX * size_jump
    pairs = _pairing(cost)
    broken = set()
    for i, j in list(pairs.items()):
        broken.update(_doubts(cost, pairs, i, j))
    for i in broken:
        pairs.pop(i, None)
    return pairs, broken


def _pairing(cost):
    """Greedy cheapest-first one-to-one pairing over the finite entries of COST."""
    pairs, used = {}, set()
    order = np.dstack(np.unravel_index(np.argsort(cost, axis=None), cost.shape))[0]
    for i, j in order:
        if not np.isfinite(cost[i, j]):
            break
        if int(i) in pairs or int(j) in used:
            continue
        pairs[int(i)] = int(j)
        used.add(int(j))
    return pairs


def _doubts(cost, pairs, i, j):
    """Tracklets to end because pair (i, j) is not clearly right (a rival within SWAP_MARGIN_PX)."""
    mine = cost[i, j]
    taken = set(pairs.values())
    out = set()
    for other in range(cost.shape[0]):                       # another tracklet reaching for this detection
        if other == i or not np.isfinite(cost[other, j]):
            continue
        if other not in pairs:                               # it has none of its own: the two have merged
            if cost[other, j] - mine < SWAP_MARGIN_PX:
                out.update((i, other))
            continue
        swapped = cost[other, j] + cost[i, pairs[other]]
        if swapped - (mine + cost[other, pairs[other]]) < SWAP_MARGIN_PX:
            out.add(i)
    for rival in range(cost.shape[1]):                       # a free detection it could take as well: a split
        if rival == j or rival in taken or not np.isfinite(cost[i, rival]):
            continue
        if cost[i, rival] - mine < SWAP_MARGIN_PX:
            out.add(i)
    return out


# --- links and paths -----------------------------------------------------------------


def _ends(slots, rest_y, t_first, t_last):
    """The slots before the first frame (sources) and after the last (sinks), as point tracklets."""
    def point(x, t):
        tracklet = Tracklet()
        tracklet.add(t, (float(x), float(rest_y), 0.0, 1.0))
        tracklet.close()
        tracklet.v0 = tracklet.v1 = (0.0, 0.0)
        tracklet.weight = 0.0
        return tracklet
    return ([point(x, t_first - REST_DT_S) for x in slots], [point(x, t_last + REST_DT_S) for x in slots])


def link_cost(a, b):
    """Cost (px) of a figure going from tracklet A's end to tracklet B's start, None if it cannot."""
    gap = b.t0 - a.t1
    if gap <= 0 or gap > GAP_MAX_S:
        return None
    dx, dy = b.p0[0] - a.p1[0], b.p0[1] - a.p1[1]
    if math.hypot(dx, dy) > REACH_PX + REACH_PX_S * gap:
        return None
    chord = (dx / gap, dy / gap)
    va = a.v1 if a.v1 is not None else chord
    vb = b.v0 if b.v0 is not None else chord
    miss = math.hypot(dx - 0.5 * (va[0] + vb[0]) * gap, dy - 0.5 * (va[1] + vb[1]) * gap)
    turn = math.hypot(va[0] - vb[0], va[1] - vb[1])
    return GAP_COST_S * gap + miss + VEL_COST_S * turn + SIZE_COST * abs(a.size1 - b.size0)


def _links_between(nodes):
    """[before][after] -> link cost or None, for every pair of NODES (sorted by t0), worked out once."""
    count = len(nodes)
    return [[link_cost(nodes[before], nodes[after]) if before < after else None for after in range(count)]
            for before in range(count)]


def _best_paths(source, nodes, sinks, between):
    """Per sink: up to K_PATHS cheapest (cost, [node indexes]) from SOURCE through NODES (sorted by t0)."""
    reach = [[] for _ in nodes]                               # per node: K cheapest (cost, path) ending there
    for index, node in enumerate(nodes):
        found = []
        first = link_cost(source, node)
        if first is not None:
            found.append((first, [index]))
        for before in range(index):
            step = between[before][index]
            if step is None:
                continue
            found.extend((cost + step, path + [index]) for cost, path in reach[before])
        reach[index] = sorted(found, key=lambda item: item[0])[:K_PATHS]
    out = []
    for sink in sinks:
        found = []
        for index, node in enumerate(nodes):
            step = link_cost(node, sink)
            if step is None:
                continue
            found.extend((cost + step, path) for cost, path in reach[index])
        direct = link_cost(source, sink)
        if direct is not None:
            found.append((direct, []))
        out.append(sorted(found, key=lambda item: item[0])[:K_PATHS])
    return out


def walk_misfit(path, nodes, x_start, x_end, t_first, t_last, walk_s=WALK_S):
    """Cost (px) of PATH's detections lying off the best straight walk from X_START to X_END."""
    if not path:
        return 0.0
    times = np.concatenate([nodes[i].times for i in path]).astype(np.float64)
    xs = np.concatenate([[point[0] for point in nodes[i].points] for i in path]).astype(np.float64)
    if x_start == x_end:
        off = np.maximum(np.abs(xs - x_start) - STAY_FREE_PX, 0.0)
        return float(WALK_COST * np.minimum(off, WALK_CAP_PX).sum() * FRAME_S)
    starts = np.arange(t_first - 0.3, max(t_last - walk_s[0], t_first) + 1e-6, WALK_STEP_S)
    lengths = np.arange(walk_s[0], walk_s[1] + 1e-6, WALK_STEP_S)
    begin, length = [grid.reshape(-1, 1) for grid in np.meshgrid(starts, lengths, indexing='ij')]
    way = np.clip((times[None, :] - begin) / length, 0.0, 1.0)
    off = np.maximum(np.abs(xs[None, :] - (x_start + (x_end - x_start) * way)) - WALK_FREE_PX, 0.0)
    return float(WALK_COST * np.minimum(off, WALK_CAP_PX).sum(axis=1).min() * FRAME_S)


def _momentum(path, nodes):
    """Per node on PATH: MOMENTUM_COST_S x the speed change from the tracklet before it to the one after.

    The first and last tracklet of a path have a slot on one side, where the
    figure stands still by definition: no momentum to keep there.
    """
    out = np.zeros(len(nodes))
    for position in range(1, len(path) - 1):
        before, after = nodes[path[position - 1]].v1, nodes[path[position + 1]].v0
        if before is None or after is None:
            continue
        out[path[position]] = MOMENTUM_COST_S * math.hypot(before[0] - after[0], before[1] - after[1])
    return out


# --- the mapping -----------------------------------------------------------------------


@dataclass
class Fit:
    mapping: list                 # start slot s ends in slot mapping[s]
    margin: float                 # px to the next best mapping
    cost: float
    paths: list                   # per start slot: tracklet indexes
    tracklets: list
    shared: list                  # tracklet indexes ridden by two figures in the chosen fit
    ranking: list                 # [(cost, mapping)] cheapest first


def fit_shuffle(frames, slots, rest_y, walk_s=WALK_S):
    """The cheapest mapping of start slots to end slots for one move's FRAMES: a Fit (None: no frames)."""
    frames = _in_time_order(frames)
    if not frames:
        return None
    nodes = _strongest(build_tracklets(frames))
    first, last = frames[0][0], frames[-1][0]
    sources, sinks = _ends(slots, rest_y, first, last)
    between = _links_between(nodes)
    options = []                                               # [start][end] -> [(cost, path, momentum)]
    for start, source in enumerate(sources):
        per_end = _best_paths(source, nodes, sinks, between)
        options.append([[(cost + walk_misfit(path, nodes, slots[start], slots[end], first, last, walk_s), path,
                          _momentum(path, nodes)) for cost, path in paths]
                        for end, paths in enumerate(per_end)])
    unused = np.array([UNUSED_COST_S * node.weight for node in nodes])
    share = np.array([SHARE_COST_S * max(node.t1 - node.t0, FRAME_S) for node in nodes])
    ranking, chosen = [], {}
    for mapping in permutations(range(SLOTS)):
        best = _cheapest(mapping, options, len(nodes), unused, share)
        if best is None:
            continue
        ranking.append((best[0], list(mapping)))
        chosen[mapping] = best[1]
    if not ranking:
        return None
    ranking.sort(key=lambda item: item[0])
    cost, mapping = ranking[0]
    margin = ranking[1][0] - cost if len(ranking) > 1 else float('inf')
    paths = chosen[tuple(mapping)]
    counts = np.zeros(len(nodes), int)
    for path in paths:
        for index in path:
            counts[index] += 1
    return Fit(mapping, float(margin), float(cost), paths, nodes,
               [int(i) for i in np.nonzero(counts >= 2)[0]], ranking)


@dataclass
class Moves:
    mapping: list                 # start slot s ends in slot mapping[s] after every move
    margin: float                 # px, the least certain move's
    cost: float
    fits: list                    # one Fit per move


def fit_moves(frames, slots, rest_y):
    """The mapping of one shuffle's FRAMES, made of one move or of several: a Moves (None: no mapping)."""
    frames = _in_time_order(frames)
    whole = fit_shuffle(frames, slots, rest_y)
    one_move = None if whole is None else Moves(whole.mapping, whole.margin, whole.cost, [whole])
    cuts = _rests_between_moves(frames, slots)
    if not cuts:
        return one_move
    edges = [float('-inf'), *cuts, float('inf')]
    fits = [fit_shuffle([f for f in frames if a <= f[0] < b], slots, rest_y, WALK_S_SPLIT)
            for a, b in zip(edges, edges[1:], strict=False)]
    if any(fit is None for fit in fits):
        return one_move
    cost = sum(fit.cost for fit in fits)
    if one_move is not None and cost + SPLIT_COST * len(cuts) >= one_move.cost:
        return one_move
    mapping = list(range(SLOTS))
    for fit in fits:
        mapping = [fit.mapping[slot] for slot in mapping]
    return Moves(mapping, min(fit.margin for fit in fits), cost, fits)


def _rests_between_moves(frames, slots):
    """Times at which all four figures stand still in the slots, the first and last rest of FRAMES left out.

    Each slot is judged on its own over a window of REST_S, so a missed
    detection does not end a rest. Of all such windows the stillest counts,
    and no second one within MOVE_MIN_S of it.
    """
    times = np.array([t for t, _figs in frames])
    held = np.array([_in_slots(figs, slots) for _t, figs in frames]).reshape(len(frames), SLOTS)   # x, NaN: empty
    found = []                                                 # (drift, middle of the window)
    for k, begin in enumerate(times):
        if begin - times[0] < MOVE_MIN_S or times[-1] - (begin + REST_S) < MOVE_MIN_S:
            continue
        window = slice(k, int(np.searchsorted(times, begin + REST_S, side='right')))
        if not (_moved(held[:k]) and _moved(held[window.stop:])):
            continue                                           # still the first rest, or already the last one
        drift = max(_drift(times[window], held[window, slot]) for slot in range(SLOTS))
        if drift <= REST_DRIFT_PX:
            found.append((drift, float(begin) + REST_S / 2))
    cuts = []
    for _drift_px, middle in sorted(found):
        if all(abs(middle - cut) >= MOVE_MIN_S for cut in cuts):
            cuts.append(middle)
    return sorted(cuts)


def _in_slots(figs, slots):
    """Per slot the x of the figure nearest to it, NaN where none is within REST_PX."""
    xs = []
    for slot in slots:
        near = [fig[0] for fig in figs if fig[3] >= REST_SCORE and abs(fig[0] - slot) <= REST_PX]
        xs.append(min(near, key=lambda x: abs(x - slot)) if near else float('nan'))
    return xs


def _moved(held):
    """True if some slot stood empty for MOVED_S in all: the figures were on their way."""
    return bool(np.isnan(held).any(axis=1).sum() * FRAME_S >= MOVED_S)


def _drift(times, xs):
    """How far (px) one slot's figure moves in a window; inf when it was not there for REST_SPAN_S of it."""
    seen = ~np.isnan(xs)
    if seen.sum() < REST_DETECTIONS or times[seen][-1] - times[seen][0] < REST_SPAN_S:
        return float('inf')
    low, high = np.percentile(xs[seen], (10, 90))              # one wild detection does not end a rest
    return float(high - low)


def _in_time_order(frames):
    """FRAMES with strictly rising times (a repeated or earlier time is dropped)."""
    out = []
    for frame in frames:
        if not out or frame[0] > out[-1][0]:
            out.append(frame)
    return out


def _strongest(nodes):
    """At most MAX_TRACKLETS tracklets, the weakest dropped, still sorted by start time."""
    if len(nodes) <= MAX_TRACKLETS:
        return nodes
    keep = sorted(nodes, key=lambda node: node.weight, reverse=True)[:MAX_TRACKLETS]
    return sorted(keep, key=lambda node: (node.t0, node.p0[0]))


def _cheapest(mapping, options, n, unused, share):
    """(cost, [path per start slot]) of the cheapest choice of one path per figure for MAPPING, or None."""
    lists = [options[start][mapping[start]] for start in range(SLOTS)]
    if any(not paths for paths in lists):
        return None
    total = np.zeros([len(paths) for paths in lists])
    count = np.zeros([len(paths) for paths in lists] + [n], np.int16)
    momentum = []
    for axis, paths in enumerate(lists):
        shape = [1] * SLOTS
        shape[axis] = len(paths)
        costs = np.array([cost for cost, _path, _turn in paths])
        used = np.zeros((len(paths), n), np.int16)
        for k, (_cost, path, _turn) in enumerate(paths):
            for index in path:
                used[k, index] = 1
        total = total + costs.reshape(shape)
        count = count + used.reshape(shape + [n])
        momentum.append(np.array([turn for _cost, _path, turn in paths]).reshape(shape + [n]))
    total = total + ((count == 0) * unused).sum(axis=-1) + (np.maximum(count - 1, 0) * share).sum(axis=-1)
    shared = count >= 2
    for turn in momentum:
        total = total + (turn * shared).sum(axis=-1)
    best = np.unravel_index(int(np.argmin(total)), total.shape)
    return float(total[best]), [lists[axis][k][1] for axis, k in enumerate(best)]


def observed(fit, frames):
    """(n frames, SLOTS) bool: the figure has a detection of its own in that frame (not a shared one)."""
    times = np.array([t for t, _figs in frames], np.float64)
    out = np.zeros((len(times), SLOTS), bool)
    for start, path in enumerate(fit.paths):
        for index in path:
            if index in fit.shared:
                continue
            out[np.isin(times, fit.tracklets[index].times), start] = True
    return out


def tracks(fit, frames, slots, rest_y):
    """(n frames, SLOTS, 3) positions (x, y, log size) of the fitted figures, filled in across gaps."""
    times = np.array([t for t, _figs in frames], np.float64)
    out = np.zeros((len(times), SLOTS, 3))
    for start, path in enumerate(fit.paths):
        end = fit.mapping[start]
        knots_t = [times[0] - REST_DT_S]
        knots_p = [(float(slots[start]), float(rest_y), 0.0)]
        for index in path:
            node = fit.tracklets[index]
            knots_t.extend(node.times)
            knots_p.extend(node.points)
        knots_t.append(times[-1] + REST_DT_S)
        knots_p.append((float(slots[end]), float(rest_y), 0.0))
        knots_p = np.asarray(knots_p, np.float64)
        for dim in range(3):
            out[:, start, dim] = np.interp(times, knots_t, knots_p[:, dim])
    return out


# --- src/detection/violetta_tracker.py ------------------------------------------------------------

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

violetta_fit = sys.modules[__name__]  # reference: was `from src.detection import violetta_fit`, the first part of this file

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
