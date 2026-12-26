"""A stand-in for the legacy bot's status page: a made ``/status`` and ``/logs`` on a port the system chose."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

USUAL_RATE = 29.4


def local_now() -> datetime:
    return datetime.now(UTC).astimezone()


def log_line(at: datetime, text: str) -> str:
    return f"[{at:%H:%M:%S}.{at.microsecond // 1000:03d}] {text}"


def capture_line(at: datetime, rate: float) -> str:
    """As the packages' logger writes it through the legacy bot's standard output."""
    said = f"age_p50_ms=0.8 age_p95_ms=3.4 backend=wgc hop_p95_ms=1.2 images_per_s={rate} overrun_count=0"
    return log_line(at, f"{at:%Y-%m-%d %H:%M:%S} [info     ] capture.stats                  {said} unwritten_count=0")


class LegacyStandIn:
    """It finishes a "minute" of capture every ``window_s``. ``rate`` may be changed at any time."""

    def __init__(self, window_s: float = 60.0) -> None:
        self.window_s = window_s
        self.rate = USUAL_RATE
        self.state = "Enabled"
        self.player: Callable[[], tuple[float, float]] = lambda: (0.5, 0.5)
        self.methods: list[str] = []  # of every request
        self.logs_read = 0
        self._began = time.monotonic()
        self._window = 0
        self._finished = USUAL_RATE
        now = local_now()
        self.lines = [capture_line(now - timedelta(minutes=n), USUAL_RATE + n % 3 / 10) for n in range(20, 0, -1)]
        self._lock = threading.Lock()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def port(self) -> int:
        return self._server.server_address[1]

    def __enter__(self) -> LegacyStandIn:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def write(self, text: str, at: datetime | None = None) -> None:
        with self._lock:
            self.lines.append(log_line(at or local_now(), text))

    def restart(self) -> None:
        """The bot is started again: its log begins anew."""
        with self._lock:
            self.lines = [log_line(local_now(), "[Bot] a new session")]

    def status(self) -> dict[str, Any]:
        self._finish_windows()
        capture = {"backend": "WGC", "window_s": 60.0, "images_per_s": self._finished, "samples_per_s": 29.0}
        capture |= {"age_ms_p50": 0.8 + self._window % 7 / 10, "age_ms_p95": 3.4, "torn": {"alpha": 0, "tiles": 0}}
        player = list(self.player())
        return {"state": self.state, "watchers_idle_s": 0.1, "player_pos": player, "capture": capture, "window": None}

    def _finish_windows(self) -> None:
        with self._lock:
            ended = int((time.monotonic() - self._began) / self.window_s)
            if ended > self._window:
                self._window, self._finished = ended, self.rate
                self.lines.append(capture_line(local_now(), self.rate))

    def _answer(self, path: str) -> dict[str, Any] | None:
        asked = urlparse(path)
        if asked.path == "/status":
            return self.status()
        if asked.path != "/logs":
            return None
        self.logs_read += 1
        count = int(parse_qs(asked.query)["lines"][0])
        with self._lock:
            return {"lines": self.lines[-count:], "total": len(self.lines)}

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def parse_request(self) -> bool:
                parsed = super().parse_request()
                stand_in.methods.append(self.command)
                return parsed

            def do_GET(self) -> None:
                answer = stand_in._answer(self.path)
                body = json.dumps(answer or {"error": "Not found"}).encode()
                self.send_response(404 if answer is None else 200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        return Handler
