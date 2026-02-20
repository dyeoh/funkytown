"""
Structured Event System
=======================

Thread-safe event bus for machine-readable logging.
Events are emitted alongside existing print() output — this does NOT replace
print(), it augments it for AI consumption.

Events are:
1. Written to logs/events.jsonl (one JSON object per line)
2. Pushed to the API server WebSocket broadcast (if running)
3. Stored in a ring buffer for query via API

Usage:
    from src.common.events import event_bus

    event_bus.emit('rune_detected', {'x': 0.5, 'y': 0.3})
    event_bus.emit('state_change', {'old': 'Idle', 'new': 'Enabled'})

    recent = event_bus.query(event_type='rune_detected', limit=10)
"""

import json
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional


EVENTS_LOG_PATH = os.path.join('logs', 'events.jsonl')
RING_BUFFER_SIZE = 1000


class EventBus:
    """Thread-safe event bus for structured events."""

    def __init__(self, log_path: str = EVENTS_LOG_PATH, buffer_size: int = RING_BUFFER_SIZE):
        self._listeners: List[Callable] = []
        self._lock = threading.Lock()
        self._buffer: List[dict] = []
        self._buffer_size = buffer_size
        self._log_path = log_path
        self._log_file = None
        self._open_log()

    def _open_log(self):
        """Open the JSONL log file for appending."""
        try:
            os.makedirs(os.path.dirname(self._log_path), exist_ok=True)
            self._log_file = open(self._log_path, 'a', encoding='utf-8', buffering=1)
        except Exception:
            self._log_file = None

    def emit(self, event_type: str, data: Dict[str, Any] = None,
             severity: str = 'info'):
        """Emit a structured event.

        Thread-safe. Can be called from any thread.

        Args:
            event_type: Event category (e.g., 'state_change', 'rune_detected')
            data: Arbitrary JSON-serializable data
            severity: 'debug', 'info', 'warning', 'error'
        """
        event = {
            'type': event_type,
            'timestamp': time.time(),
            'severity': severity,
            'data': data or {},
        }

        with self._lock:
            # Ring buffer
            self._buffer.append(event)
            if len(self._buffer) > self._buffer_size:
                self._buffer = self._buffer[-self._buffer_size:]

        # Write to JSONL log
        if self._log_file:
            try:
                self._log_file.write(json.dumps(event) + '\n')
            except Exception:
                pass

        # Notify listeners (API server, etc.)
        for listener in self._listeners:
            try:
                listener(event)
            except Exception:
                pass

    def subscribe(self, callback: Callable[[dict], None]):
        """Register a listener for all events."""
        with self._lock:
            self._listeners.append(callback)

    def unsubscribe(self, callback: Callable[[dict], None]):
        """Remove a listener."""
        with self._lock:
            self._listeners = [l for l in self._listeners if l is not callback]

    def query(self, event_type: str = None, since: float = None,
              severity: str = None, limit: int = 100) -> List[dict]:
        """Query recent events with optional filtering.

        Args:
            event_type: Filter by event type
            since: Only events after this timestamp
            severity: Filter by severity level
            limit: Max results to return

        Returns:
            List of matching events, most recent last
        """
        with self._lock:
            results = list(self._buffer)

        if event_type:
            results = [e for e in results if e['type'] == event_type]
        if since:
            results = [e for e in results if e['timestamp'] > since]
        if severity:
            results = [e for e in results if e['severity'] == severity]

        return results[-limit:]


# Global singleton
event_bus = EventBus()
