"""
Movement State Singleton
========================

Lightweight shared state that the movement system (Move/Adjust) writes to
and the API server reads from. Thread-safe via GIL-atomic attribute
assignment (same pattern as config.player_pos).

Usage:
    from src.common.movement_state import movement_state

    # Writer (Adjust/Move thread):
    movement_state.start('adjust', target=(0.5, 0.3))
    movement_state.update_step(step=1, phase='x_walk', error=0.05)
    movement_state.record_position(0.52, 0.31)
    movement_state.end(success=True)

    # Reader (API thread):
    snapshot = movement_state.snapshot()
"""

import time
from collections import deque


# Maximum position history entries (ring buffer)
_HISTORY_SIZE = 50


class MovementState:
    """Singleton tracking the active Move/Adjust operation."""

    def __init__(self):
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
        self.record_position(self.position[0], self.position[1])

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
        self._last_result = self.snapshot()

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
        }

    @property
    def last_result(self):
        """Snapshot of the most recently completed movement."""
        return self._last_result


# Global singleton
movement_state = MovementState()
