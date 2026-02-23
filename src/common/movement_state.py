"""
Movement State Singleton
========================

Lightweight shared state that the movement system (Move/Adjust) writes to
and the API server reads from. Thread-safe via GIL-atomic attribute
assignment (same pattern as config.player_pos).

Includes session-level statistics for movement observability:
total movements, success rate, average error, per-type metrics,
convergence rate and overshoot tracking.

Usage:
    from src.common.movement_state import movement_state

    # Writer (Adjust/Move thread):
    movement_state.start('adjust', target=(0.5, 0.3))
    movement_state.update_step(step=1, phase='x_walk', error=0.05)
    movement_state.record_position(0.52, 0.31)
    movement_state.end(success=True)

    # Reader (API thread):
    snapshot = movement_state.snapshot()
    stats = movement_state.session_stats()
"""

import time
from collections import deque


# Maximum position history entries per movement (ring buffer)
_HISTORY_SIZE = 200


def _emit(event_type, data):
    """Emit a movement event via the global event bus (best-effort)."""
    try:
        from src.common.events import event_bus
        event_bus.emit(event_type, data)
    except Exception:
        pass


class MovementState:
    """Singleton tracking the active Move/Adjust operation and session stats."""

    def __init__(self):
        # Current movement state
        self.active = False
        self.type = ''              # 'move', 'adjust', 'rune'
        self.target = (0.0, 0.0)
        self.position = (0.0, 0.0)
        self.error = 0.0
        self.velocity = (0.0, 0.0)
        self.step = 0
        self.max_steps = 0
        self.phase = ''             # 'x_walk', 'y_rope', 'y_drop', 'y_recovery', 'settling'
        self.path = []              # A* path nodes (for Move)
        self.started_at = 0.0
        self.ended_at = 0.0
        self.success = None         # None while active, True/False when done
        self.flags = {
            'y_settled': False,
            'edge_hits': 0,
            'oscillation_count': 0,
            'stuck_count': 0,
            'reversals': 0,
        }
        self._history = deque(maxlen=_HISTORY_SIZE)

        # Last completed result (for post-mortem queries)
        self._last_result = None

        # Session-level statistics
        self._session_stats = _SessionStats()

        # Per-movement convergence tracking
        self._min_error_seen = float('inf')
        self._overshoot_count = 0

    def start(self, movement_type, target, max_steps=0, path=None):
        """Called when a Move or Adjust begins."""
        from src.common import config
        self.active = True
        self.type = movement_type
        self.target = tuple(target)
        self.position = tuple(config.player_pos)
        self.error = 0.0
        self.velocity = (0.0, 0.0)
        self.step = 0
        self.max_steps = max_steps
        self.phase = 'starting'
        self.path = list(path) if path else []
        self.started_at = time.perf_counter()
        self.ended_at = 0.0
        self.success = None
        self.flags = {
            'y_settled': False,
            'edge_hits': 0,
            'oscillation_count': 0,
            'stuck_count': 0,
            'reversals': 0,
        }
        self._history.clear()
        self._min_error_seen = float('inf')
        self._overshoot_count = 0
        self.record_position(self.position[0], self.position[1])
        _emit('movement_start', {
            'type': movement_type,
            'target': list(self.target),
            'position': list(self.position),
        })

    def update_step(self, step, phase, error, d_x=0.0, d_y=0.0,
                    velocity_x=0.0, flags=None):
        """Called each iteration of the Adjust/Move loop."""
        from src.common import config
        self.step = step
        self.phase = phase
        self.error = error
        self.position = tuple(config.player_pos)
        self.velocity = (velocity_x, 0.0)
        if flags:
            self.flags.update(flags)

        # Track convergence: detect overshoot (error increased after reaching minimum)
        if error < self._min_error_seen:
            self._min_error_seen = error
        elif error > self._min_error_seen * 1.5 and self._min_error_seen < float('inf'):
            self._overshoot_count += 1

        self.record_position(self.position[0], self.position[1])

    def record_position(self, x, y):
        """Record a position sample with timestamp."""
        self._history.append({
            't': round(time.perf_counter(), 4),
            'x': round(x, 4),
            'y': round(y, 4),
        })

    def end(self, success, final_error=0.0):
        """Called when Move/Adjust completes."""
        self.active = False
        self.success = success
        self.error = final_error
        self.ended_at = time.perf_counter()
        self.phase = 'done'

        # Record in session stats
        duration = self.ended_at - self.started_at if self.started_at > 0 else 0
        self._session_stats.record(
            movement_type=self.type,
            success=success,
            final_error=final_error,
            duration=duration,
            steps=self.step,
            overshoot_count=self._overshoot_count,
            flags=dict(self.flags),
        )

        self._last_result = self.snapshot()
        _emit('movement_end', {
            'type': self.type,
            'success': success,
            'error': round(final_error, 5),
            'duration_ms': round(duration * 1000),
            'steps': self.step,
            'overshoots': self._overshoot_count,
        })

    def snapshot(self):
        """Return a JSON-serializable snapshot of current state."""
        duration_ms = 0
        if self.started_at > 0:
            end = self.ended_at if self.ended_at > 0 else time.perf_counter()
            duration_ms = round((end - self.started_at) * 1000)

        return {
            'active': self.active,
            'type': self.type,
            'target': list(self.target),
            'position': list(self.position),
            'error': round(self.error, 5),
            'velocity': list(self.velocity),
            'step': self.step,
            'max_steps': self.max_steps,
            'phase': self.phase,
            'success': self.success,
            'duration_ms': duration_ms,
            'flags': dict(self.flags),
            'path': [list(p) for p in self.path],
            'history': list(self._history),
            'overshoot_count': self._overshoot_count,
        }

    @property
    def last_result(self):
        """Snapshot of the most recently completed movement."""
        return self._last_result

    def session_stats(self):
        """Return session-level movement statistics."""
        return self._session_stats.summary()

    def movement_history(self, limit=50):
        """Return last N completed movement results."""
        return self._session_stats.recent(limit)

    def movement_analysis(self):
        """Return per-type accuracy analysis, overshoot frequency, stuck patterns."""
        return self._session_stats.analysis()


class _SessionStats:
    """Accumulates session-level movement statistics."""

    def __init__(self):
        self._total = 0
        self._success = 0
        self._errors = []         # Final errors
        self._durations = []      # Durations in seconds
        self._by_type = {}        # Per-type counters
        self._recent = deque(maxlen=200)
        self._total_overshoots = 0
        self._total_stuck = 0
        self._total_oscillations = 0

    def record(self, movement_type, success, final_error, duration,
               steps, overshoot_count, flags):
        """Record a completed movement."""
        self._total += 1
        if success:
            self._success += 1
        self._errors.append(final_error)
        self._durations.append(duration)
        self._total_overshoots += overshoot_count
        self._total_stuck += flags.get('stuck_count', 0)
        self._total_oscillations += flags.get('oscillation_count', 0)

        # Per-type tracking
        if movement_type not in self._by_type:
            self._by_type[movement_type] = {'total': 0, 'success': 0, 'errors': []}
        entry = self._by_type[movement_type]
        entry['total'] += 1
        if success:
            entry['success'] += 1
        entry['errors'].append(final_error)

        self._recent.append({
            'type': movement_type,
            'success': success,
            'error': round(final_error, 5),
            'duration_ms': round(duration * 1000),
            'steps': steps,
            'overshoots': overshoot_count,
            'flags': flags,
            'timestamp': round(time.perf_counter(), 2),
        })

    def summary(self):
        """High-level session statistics."""
        avg_error = sum(self._errors) / len(self._errors) if self._errors else 0
        avg_duration = sum(self._durations) / len(self._durations) if self._durations else 0
        return {
            'total_movements': self._total,
            'success_count': self._success,
            'success_rate': round(self._success / self._total, 3) if self._total else 0,
            'avg_error': round(avg_error, 5),
            'avg_duration_ms': round(avg_duration * 1000),
            'total_overshoots': self._total_overshoots,
            'total_stuck': self._total_stuck,
            'total_oscillations': self._total_oscillations,
        }

    def recent(self, limit=50):
        """Return last N completed movement records."""
        entries = list(self._recent)
        return entries[-limit:]

    def analysis(self):
        """Per-type breakdown and pattern detection."""
        by_type = {}
        for mtype, data in self._by_type.items():
            errors = data['errors']
            avg_err = sum(errors) / len(errors) if errors else 0
            by_type[mtype] = {
                'total': data['total'],
                'success': data['success'],
                'success_rate': round(data['success'] / data['total'], 3) if data['total'] else 0,
                'avg_error': round(avg_err, 5),
            }

        return {
            'by_type': by_type,
            'overshoot_frequency': round(
                self._total_overshoots / self._total, 2
            ) if self._total else 0,
            'stuck_frequency': round(
                self._total_stuck / self._total, 2
            ) if self._total else 0,
        }


# Global singleton
movement_state = MovementState()
