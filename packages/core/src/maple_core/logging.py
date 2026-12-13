"""Structured logging (structlog over stdlib logging).

* Console: human-readable. File: JSON lines with size-based rotation.
* A ring buffer keeps the newest records for ``GET /v1/logs``; ``configure_logging`` returns it.
* ``print`` is banned in package code (ruff T20); use ``get_logger(__name__)``.
"""

from __future__ import annotations

import logging
import logging.handlers
import threading
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import structlog

DEFAULT_RING_SIZE = 2000
FILE_MAX_BYTES = 10 * 1024 * 1024
FILE_BACKUPS = 5
_RESERVED = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {"message", "asctime"}
_STRUCTLOG_META = frozenset({"event", "level", "logger", "timestamp"})  # carried by the record itself


def _plain(value: object) -> object:
    """``value`` if JSON can carry it as it is, else its text (a path, an exception, a dataclass)."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


class RingBufferHandler(logging.Handler):
    """Keeps the newest ``capacity`` records as plain dicts (thread-safe)."""

    def __init__(self, capacity: int = DEFAULT_RING_SIZE) -> None:
        super().__init__()
        self._records: deque[dict[str, Any]] = deque(maxlen=capacity)
        self._lock_ = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        """Store the record as a dict (message formatted, extra fields kept)."""
        fields = {k: v for k, v in record.__dict__.items() if k not in _RESERVED and not k.startswith("_")}
        event = record.msg
        if isinstance(event, dict):  # a structlog call: the event dict travels as the record's message
            structured = cast("dict[str, Any]", event)
            fields.update({k: v for k, v in structured.items() if k not in _STRUCTLOG_META})
            event = structured.get("event", "")
        else:
            event = record.getMessage()
        fields = {key: _plain(value) for key, value in fields.items()}  # the ring is served as JSON
        entry = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC),
            "level": record.levelname.lower(),
            "event": str(event),
            "logger": record.name,
            "fields": fields,
        }
        with self._lock_:
            self._records.append(entry)

    def tail(self, lines: int) -> list[dict[str, Any]]:
        """The newest ``lines`` records, oldest first."""
        with self._lock_:
            items = list(self._records)
        return items[-lines:] if lines > 0 else []


def configure_logging(
    level: str = "INFO", log_file: Path | None = None, *, json_console: bool = False
) -> RingBufferHandler:
    """Configure stdlib + structlog once at process start; returns the ring buffer it installed."""
    ring = RingBufferHandler()
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    console_renderer: Any = structlog.processors.JSONRenderer() if json_console else structlog.dev.ConsoleRenderer()
    console = logging.StreamHandler()
    console.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, console_renderer],
            foreign_pre_chain=shared,
        )
    )

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level.upper())
    root.addHandler(console)
    root.addHandler(ring)
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_file, maxBytes=FILE_MAX_BYTES, backupCount=FILE_BACKUPS, encoding="utf-8"
        )
        file_handler.setFormatter(
            structlog.stdlib.ProcessorFormatter(
                processors=[
                    structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    structlog.processors.JSONRenderer(),
                ],
                foreign_pre_chain=shared,
            )
        )
        root.addHandler(file_handler)
    return ring


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """A structlog logger bound to ``name`` (use ``__name__``)."""
    return structlog.stdlib.get_logger(name)
