"""What a loop turn costs while clients use the local API, against the same without it.

Run by hand, never by CI or pytest: ``python packages/agent/benchmarks/measure_api_load.py``, on a
machine with nothing better to do. It takes about 20 s, listens on a free loopback port, and runs
its clients in a second process so that they do not share the interpreter with the bot thread.

A turn is ``run_next`` with nothing to do and one published snapshot that changed. Between two
turns the loop sleeps 5 ms; how late it wakes shows how long somebody else held the interpreter.
"""

from __future__ import annotations

import http.client
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from ipaddress import IPv4Address
from itertools import count
from pathlib import Path

import numpy as np
from maple_agent.api import ApiSettings, ApiSources, DebugFiles, LocalApi, read_version
from maple_agent.control import CommandRegistry, ControlSurface
from maple_core.bus import EventBus
from maple_core.secrets import EnvStore, SecretResolver
from maple_core.timing import NEVER
from maple_vision.frames import Image
from test_bench_agent import full_status

TOKEN = "t" * 40
PAUSE_S = 0.005
MEASURE_S = 1.6
CLIENTS_S = 2.4  # they start before the measurement and end after it
STATUS_POLLERS = 4
SCENES = (  # seconds between two requests of a poller, and one more page polled by a fifth client
    (1.0, ""),
    (0.05, ""),
    (0.0, ""),
    (0.5, "/v1/logs?lines=2000"),
    (0.5, "/v1/memory"),
    (0.5, "/v1/screenshot"),
    (0.5, "/v1/debug/files"),
)


class Logs:
    """A full ring buffer."""

    def tail(self, lines: int) -> list[dict[str, object]]:
        fields = {"a_ms": 12, "reason": "window", "path": "logs/debug/x.png"}
        now = datetime.now(UTC)
        return [
            {"ts": now, "level": "info", "event": "a.b", "logger": "maple.test", "fields": fields} for _ in range(lines)
        ]


class Frames:
    """A smooth picture of the game's size."""

    def __init__(self) -> None:
        rows, columns = np.mgrid[0:768, 0:1366]
        self.frame: Image = np.dstack([rows // 4, columns // 6, (rows + columns) // 9]).astype(np.uint8)

    def screenshot(self) -> Image:
        return self.frame

    def minimap(self) -> Image:
        return self.frame[:150, :250]


def say(text: str) -> None:
    sys.stdout.write(f"{text}\n")
    sys.stdout.flush()


# --- the clients' process -------------------------------------------------------------


def poll(port: int, path: str, pause_s: float, end: float) -> None:
    while time.perf_counter() < end:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("GET", path, headers={"Authorization": f"Bearer {TOKEN}"})
        answer = connection.getresponse()
        answer.read()
        connection.close()
        assert answer.status == 200, answer.status
        time.sleep(pause_s)


def listen(port: int, end: float) -> None:
    head = f"GET /v1/events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {TOKEN}\r\n\r\n"
    events = 0
    with socket.create_connection(("127.0.0.1", port), 5) as sock:
        sock.sendall(head.encode())
        sock.settimeout(0.5)
        while time.perf_counter() < end:
            try:
                events += sock.recv(65536).count(b"\ndata: ")
            except TimeoutError:
                continue
    say(f"    the stream carried {events} events")


def clients(port: int, pause_s: float, page: str) -> None:
    end = time.perf_counter() + CLIENTS_S
    threads = [threading.Thread(target=poll, args=(port, "/v1/status", pause_s, end)) for _ in range(STATUS_POLLERS)]
    threads.append(threading.Thread(target=listen, args=(port, end)))
    if page:
        threads.append(threading.Thread(target=poll, args=(port, page, pause_s, end)))
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(CLIENTS_S + 10)


# --- the agent's process --------------------------------------------------------------


def measure(control: ControlSurface, numbers: Iterator[int]) -> str:
    turns: list[float] = []
    late: list[float] = []
    end = time.perf_counter() + MEASURE_S
    while time.perf_counter() < end:
        before = time.perf_counter()
        time.sleep(PAUSE_S)
        begin = time.perf_counter()
        control.run_next(NEVER)
        control.publish_snapshot(lambda: full_status(next(numbers)))
        turns.append(time.perf_counter() - begin)
        late.append(begin - before - PAUSE_S)
    return f"turn {spread(turns)} | wakes late {spread(late)} (us, n={len(turns)})"


def spread(values: list[float]) -> str:
    ranked = [value * 1e6 for value in sorted(values)]
    return f"p50 {ranked[len(ranked) // 2]:.0f} p95 {ranked[int(len(ranked) * 0.95)]:.0f} max {ranked[-1]:.0f}"


def main() -> None:
    root = Path(__file__).resolve().parents[3]
    control = ControlSurface(CommandRegistry(), EventBus())
    numbers = count()
    sources = ApiSources(
        control=control,
        version=read_version(root, datetime.now(UTC)),
        logs=Logs(),
        frames=Frames(),
        files=DebugFiles({"debug": root / "logs" / "debug"}),
        metrics=list,
    )
    settings = ApiSettings.model_construct(bind_host=IPv4Address("127.0.0.1"), port=0, token="env:T")
    api = LocalApi(settings, SecretResolver([EnvStore({"T": TOKEN})]), sources)
    say(f"without the API: {measure(control, numbers)}")
    api.start()
    assert api.wait_listening(5)
    assert api.address is not None
    try:
        say(f"nobody connected: {measure(control, numbers)}")
        for pause_s, page in SCENES:
            command = (sys.executable, __file__, str(api.address[1]), str(pause_s), page)
            with subprocess.Popen(command) as process:
                time.sleep((CLIENTS_S - MEASURE_S) / 2)
                say(f"every {pause_s} s {page or 'status only'}: {measure(control, numbers)}")
                process.wait(CLIENTS_S + 10)
    finally:
        control.close()
        api.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        clients(int(sys.argv[1]), float(sys.argv[2]), sys.argv[3])
    else:
        main()
