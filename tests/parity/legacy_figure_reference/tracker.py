"""Figure-tracking Lie Detector: the pose filter with the motion tracker as a second opinion.

The pose filter (pose_filter.py) always owns the cursor. For a non-round
shape, while the motion tracker (motion.py) is more than PROPOSE_APART shape
sizes away, a share of the filter's particles is restarted at the motion
tracker's point every field, and the evidence of the following fields decides
whether they live. Round shapes get no proposals (the filter alone held both
circles, and a motion tracker 200 px off pulled it away), so for them the
motion tracker is not run at all.

A motion tracker that moves faster than any shape has lost it: it restarts at
the filter's pose and proposes nothing until it has moved at a plausible speed
for a while. The other way round too: a confident filter restarts a motion
tracker that has been elsewhere for a while. Both predict per game frame, not
per elapsed time (motion.StepClock).

Ported from the research repo (bubut lie_detector/figure_seg/combine.py, same
author) with identical arithmetic. Scored there on nine recorded rounds with
this module's lock-on (2026-12-07): on the shape until success 99.3% in easy
mode and 99.9% in hard mode; the motion tracker alone 75.7% and 93.1%.

    tracker = FigureTracker(lock_xy, lock_mask, t0)     # play px, bool play-area mask
    x, y = tracker.update(play_bgr, t, earlier)          # play px; earlier: the last few fields captured
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from .motion import DUP_DIFF, SCALE, MotionTracker, prepare  # reference: was `from src.detection.figure.motion`
from .pose_filter import PoseFilter  # reference: was `from src.detection.figure.pose_filter`
from .template import aim_point  # reference: was `from src.detection.figure.template`

ROUND_PERIOD = 15.0                 # symmetry period (deg) up to which a shape is round: no proposals
PROPOSE_SHARE = 0.15                # of the filter's particles, per field
PROPOSE_APART = 0.35                # x the shape's size between the two before the motion tracker proposes
PROPOSE_MAX_SPEED = 300.0           # half px / s: a motion tracker faster than any shape has lost it ...
PROPOSE_SETTLE = 8                  # ... no proposals until it has moved slower for this many fields in a row
VISIBLE = 0.2                       # filter's visible share above this: it is sure of itself
RECOVER = 0.80                      # ... or its after-fade score at least this x its running level
BASE_KEEP = 0.70                    # the running level only follows scores at least this x itself
BASE_EMA = 0.10
RESTART_APART, RESTART_FRAMES = 1.2, 5
# Motion is measured against the newest earlier field, but never over less than PAIR_MIN_S. Which gap
# hardly matters (replays of 60 fps clips, 2026-12-16: 17 / 33 / 50 ms 98.2 / 95.6 / 97.2% on the shape
# at 100 ms an update); insisting on ~50 ms skipped good fields 33 ms old and did worse.
PAIR_MIN_S = 0.010
PAIR_TRIES = 3                      # fields compared with this one: each costs a grey conversion
LOGGED_CUES = ('rim', 'lite', 'mot_rim', 'dif_rim')


def _now():
    return time.perf_counter(), time.thread_time()


def _since(started):
    """(wall ms, thread CPU ms) since STARTED (a _now())."""
    return (time.perf_counter() - started[0]) * 1000, (time.thread_time() - started[1]) * 1000


class FigureTracker:
    """Lock-on shape -> cursor point, frame by frame."""

    kind = 'filter'

    def __init__(self, lock_xy, lock_mask, t0):
        self.pf = PoseFilter(lock_xy, lock_mask, t0)
        self.round = self.pf.period <= ROUND_PERIOD
        self.motion = None if self.round else MotionTracker(lock_xy, lock_mask, t0)
        self.size = self.pf.size                                # half px
        self.proposals, self.restarts, self.jumps = 0, 0, 0
        self.base, self.far = None, 0
        self.motion_prev, self.n_seen, self.quiet = None, 0, 0
        self.out = self.pf.est
        self.timings = {}            # the last update's stages: name -> (wall ms, thread CPU ms)

    @classmethod
    def taking_over(cls, lock_mask, state, t, age=0.0):
        """A tracker that goes on from another one's aim_state(), AGE seconds old, in the middle of a round."""
        x, y = aim_point(*state['xy'], state['angle'], (-state['aim_off'][0], -state['aim_off'][1]))
        centre = (x + state['vel'][0] * age, y + state['vel'][1] * age)
        tracker = cls(centre, lock_mask, t)
        pf = tracker.pf
        pf.launched, pf.mode, pf.faded, pf.white_share = True, 'track', True, 0.0
        pf.pose = pf.led = (*pf.lock_xy, state['angle'] + state['spin'] * age)
        pf.vel, pf.spin = (state['vel'][0] * SCALE, state['vel'][1] * SCALE), state['spin']
        if tracker.motion is not None:
            tracker.motion.restart(pf.pose[:2], pf.vel, t)
        return tracker

    @property
    def launched(self):
        """True once the target has left its lock position."""
        return self.pf.launched

    @property
    def fields(self):
        """Distinct fields consumed (a repeated frame changes nothing)."""
        return self.pf.n_fields

    def update(self, play_bgr, t, earlier=()):
        """One frame -> the cursor point (play px).

        earlier: [(play area, capture time), ...] captured shortly before this
        one, solved or not. Without them motion is measured against the last
        field solved.
        """
        self.timings = {}
        started = _now()
        prepared = prepare(play_bgr)
        self._pair(earlier, prepared[0], t)
        if self.motion is None:
            shared = {'gray': prepared[0], 'cross': prepared[1], 'flow': None, 'prev': None}
            self.out = self.pf.update(play_bgr, t, None, shared)
            self._timed_filter(started)
            return self.out
        self.motion.update(play_bgr, t, prepared)
        self.timings['motion'] = _since(started)
        self._check_speed(t)
        proposal = None
        if self.pf.p is not None and self._apart() > PROPOSE_APART and not self.quiet:
            proposal = (self._motion_xy(), (float(self.motion.x[2]), float(self.motion.x[3])), PROPOSE_SHARE)
            self.proposals += 1
        started = _now()
        self.out = self.pf.update(play_bgr, t, proposal, self.motion.shared)
        self._timed_filter(started)
        if self.pf.p is not None:
            self._check_motion_tracker(t)
        return self.out

    def _pair(self, earlier, gray, t):
        """Choose the field motion is measured against: the newest earlier one that differs.

        A slow solver skips fields that were captured all the same. Motion
        against its own last field grows with its update time; against a field
        shortly before this one it looks as it does to a fast solver. Only the
        measurement changes: both trackers still predict over the whole time.

        The capture repeats fields when the game draws slowly (13 new ones a
        second in 43 captured, 2026-12-14): a repeat of this one shows no
        motion, so the next older is tried; a repeat of the last field
        solved is no news, so everything stays as without a pair.
        """
        pf, fields = self.pf, self.pf.fields
        trackers = [pf] if self.motion is None else [pf, self.motion]
        for tracker in trackers:
            tracker.pair_dt = None
        if pf.p is None or fields.prev is None or float(cv2.absdiff(gray, fields.prev).mean()) < DUP_DIFF:
            return                                          # before the launch, or a repeat of the last one solved
        usable = [(play, at) for play, at in earlier if at > pf.t_prev and t - at >= PAIR_MIN_S]
        for play, at in sorted(usable, key=lambda field: -field[1])[:PAIR_TRIES]:
            before, cross, _ = prepare(play)
            if float(cv2.absdiff(gray, before).mean()) < DUP_DIFF:
                continue
            if float(cv2.absdiff(before, fields.prev).mean()) < DUP_DIFF:
                return
            fields.prev, fields.prev_cross = before, cross
            pf.prev_gray = before.astype(np.float32)
            if self.motion is not None:
                self.motion.prev, self.motion.prev_mask = before, cross
            for tracker in trackers:
                tracker.pair_dt = max(1e-3, t - at)
            return

    def _timed_filter(self, started):
        """Split the pose filter's time into its background model and the rest."""
        whole, background = _since(started), self.pf.background_took
        self.timings['background'] = background
        self.timings['filter'] = (whole[0] - background[0], whole[1] - background[1])

    def aim_state(self):
        """What the cursor needs to follow the shape between frames (play px, degrees, seconds).

        The cursor point, the angle of the pose it was aimed at, the pose's
        velocity and spin, and the aim point's offset from the shape's centre
        at angle 0.
        """
        pf = self.pf
        velocity, spin = (0.0, 0.0), 0.0
        if pf.launched:
            velocity, spin = (pf.vel[0] / SCALE, pf.vel[1] / SCALE), pf.spin
        offset = (0.0, 0.0)
        if pf.p is not None:                                    # before the launch: the lock centre
            offset = (pf.tpl.aim_off[0] / SCALE, pf.tpl.aim_off[1] / SCALE)
        return {'xy': self.out, 'angle': pf.led[2], 'vel': velocity, 'spin': spin, 'aim_off': offset}

    def describe(self):
        """The shape as this tracker sees it, for the round's summary."""
        return {'period': self.pf.period, 'thin': bool(self.pf.smp.thin), 'round': self.round,
                'size': round(self.size / SCALE, 1)}

    def counters(self):
        """What happened so far, for the round's summary."""
        return {'proposals': self.proposals, 'restarts': self.restarts, 'jumps': self.jumps}

    def snapshot(self):
        """This frame's state for the round log (play px)."""
        pf = self.pf
        row = {'est': _px(self.out), 'pose': _px(pf.pose[:2]) + [round(float(pf.pose[2]), 1)],
               'vel': _px(pf.vel), 'spin': round(float(pf.spin), 1), 'mode': pf.mode,
               'visible': round(float(pf.white_share), 3), 'faded': bool(pf.faded),
               'outlier': bool(pf.outlier),
               'n_eff': round(float(pf.n_eff), 1), 'spread': round(float(pf.spread) / SCALE, 1),
               'step': round(float(pf.step), 4), 'fields': pf.n_fields,
               'pair': None if pf.pair_dt is None else round(float(pf.pair_dt), 4),
               'proposals': self.proposals, 'restarts': self.restarts, 'jumps': self.jumps,
               'quiet': self.quiet}
        if pf.here is not None:
            row['cues'] = {name: round(float(pf.here[name][0]), 3) for name in LOGGED_CUES}
        if self.motion is not None:
            row['motion'] = _px(self._motion_xy())
            row['motion_mode'] = self.motion.mode
            row['apart'] = round(self._apart() * self.size / SCALE, 1)
        return row

    # --- the two trackers checking each other ---------------------------------

    def _motion_xy(self):
        return float(self.motion.x[0]), float(self.motion.x[1])

    def _apart(self):
        """Distance between the two trackers, in shape sizes."""
        mx, my = self._motion_xy()
        return float(np.hypot(self.pf.pose[0] - mx, self.pf.pose[1] - my)) / max(1.0, self.size)

    def _check_speed(self, t):
        """A motion tracker that moved faster than any shape is not trusted until it has settled.

        At the first such move it restarts at the filter's pose. Not at every
        one: a filter that is itself behind would then pull it back each
        field, and its way back to the shape is fast as well.
        """
        if self.motion.n_new == self.n_seen:
            return                                              # a repeated field
        self.n_seen = self.motion.n_new
        if not self._jumped():
            self.quiet = max(0, self.quiet - 1)
        else:
            if self.quiet == 0:
                self._restart_motion(t)
            self.quiet, self.jumps = PROPOSE_SETTLE, self.jumps + 1
        self.motion_prev = self._motion_xy()

    def _jumped(self):
        if self.motion_prev is None or self.pf.p is None:
            return False
        mx, my = self._motion_xy()
        step = float(np.hypot(mx - self.motion_prev[0], my - self.motion_prev[1]))
        return step / self.motion.dt_used > PROPOSE_MAX_SPEED   # over the time step the motion tracker used

    def _check_motion_tracker(self, t):
        """A filter that is sure of itself restarts a motion tracker that stayed elsewhere."""
        pf = self.pf
        visible = pf.white_share >= VISIBLE and not pf.faded
        if not visible and not pf.outlier:
            if self.base is None:
                self.base = pf.faded_score
            elif pf.faded_score >= BASE_KEEP * self.base:
                self.base = (1 - BASE_EMA) * self.base + BASE_EMA * pf.faded_score
        sure = visible or (self.base is not None and pf.faded_score >= RECOVER * self.base)
        self.far = self.far + 1 if (sure and self._apart() > RESTART_APART) else 0
        if self.far >= RESTART_FRAMES:
            self._restart_motion(t)
            self.far = 0

    def _restart_motion(self, t):
        self.motion.restart(self.pf.pose[:2], self.pf.vel, t)
        self.motion_prev = None                                 # its next step is not a speed
        self.restarts += 1


def _px(pair):
    """A half-px pair or the cursor point as rounded play px for the log."""
    return [round(float(pair[0]), 1), round(float(pair[1]), 1)]
