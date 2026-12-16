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
