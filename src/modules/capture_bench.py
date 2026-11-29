"""Capture benchmark: which screen-capture path delivers the game fastest and freshest.

    python -m src.modules.capture_bench [--seconds 8] [--json out.json]

Runs in its own process (no GIL shared with the bot). Each backend runs for a
few seconds against the game window and a small probe window this process
draws itself:

* wgc_monitor_full  WGC monitor capture, copying the whole monitor per image (legacy)
* wgc_monitor_crop  WGC monitor capture, copying only the game client
* wgc_window        WGC window capture of the game (CreateForWindow)
* wgc_window_probe  WGC window capture of the probe window (latency of the window path)
* mss_client        GDI BitBlt (mss) of the game client, polled
* mss_minimap       GDI BitBlt of only a minimap-sized rectangle, polled
* dxgi              DXGI desktop duplication (windows-capture), if it works here

Per backend: images delivered/s, unique images/s (content changed), the WGC
cadence from Frame.timespan (what Windows composed) vs callback arrival, the
delay from capture to our callback, callback/grab cost, black frames, CPU %,
and for backends that see the probe: flip -> image-available latency.

The probe window cycles four colours every FLIP_S; a captured frame showing
colour k is matched to the latest flip to k, so latency = seen_at - flip_at
(Tk paint + DWM composition + capture + our copy).

Run in the interactive session; the game should be in game (moving helps:
unique-image rate on a static screen says little).
"""

from __future__ import annotations

import argparse
import ctypes
import json
import threading
import time
import tkinter as tk
from ctypes import wintypes
from dataclasses import asdict, dataclass, field

import numpy as np

GAME_TITLE = 'MapleStory'
DIALOG_CLASS = '#32770'
FLIP_S = 0.25
PROBE_COLOURS = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255))
PROBE_SIZE = (160, 120)
MINIMAP_RECT = (10, 71, 237, 72)  # client x, y, w, h (Laboratory minimap, 1366x768)
BLACK_MEAN, BLACK_STD = 2.0, 1.0
TICKS_PER_S = 10_000_000  # Frame.timespan is SystemRelativeTime in 100 ns units
POLL_S = 0.002

user32 = ctypes.windll.user32
DPI_PER_MONITOR_V2 = ctypes.c_void_p(-4)
DPI_NAMES = {0: 'unaware', 1: 'system', 2: 'per_monitor'}


def set_dpi_awareness() -> str:
    """Per-monitor DPI v2 so rects and captures are physical pixels; returns what is in effect."""
    try:
        user32.SetProcessDpiAwarenessContext(DPI_PER_MONITOR_V2)
        awareness = user32.GetAwarenessFromDpiAwarenessContext(user32.GetThreadDpiAwarenessContext())
        return f'{DPI_NAMES.get(awareness, awareness)} (system dpi {user32.GetDpiForSystem()})'
    except AttributeError:
        user32.SetProcessDPIAware()
        return 'system (old Windows)'


def find_game_window() -> int | None:
    """The game window (not a same-titled native dialog)."""
    hwnd = user32.FindWindowExW(None, None, None, GAME_TITLE)
    while hwnd:
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, name, 64)
        if name.value != DIALOG_CLASS:
            return hwnd
        hwnd = user32.FindWindowExW(None, hwnd, None, GAME_TITLE)
    return None


def client_rect(hwnd: int) -> tuple[int, int, int, int]:
    """(left, top, width, height) of the client area in screen pixels (may be negative)."""
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    origin = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    return origin.x, origin.y, rect.right - rect.left, rect.bottom - rect.top


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 2)


@dataclass
class Result:
    """What one backend did in its run."""

    backend: str
    seconds: float = 0.0
    ok: bool = True
    error: str = ''
    images: int = 0
    unique: int = 0
    black: int = 0
    images_per_s: float = 0.0
    unique_per_s: float = 0.0
    cadence_ms_p50: float | None = None  # from Frame.timespan (what Windows delivered)
    capture_to_callback_ms_p50: float | None = None
    capture_to_callback_ms_p95: float | None = None
    cost_ms_p50: float | None = None  # our copy / grab per image
    cost_ms_p95: float | None = None
    cpu_pct: float | None = None
    probe_latency_ms_p50: float | None = None
    probe_latency_ms_p95: float | None = None
    probe_samples: int = 0
    frame_size: list[int] = field(default_factory=list)


class Probe:
    """A small window cycling colours; remembers when it flipped to each."""

    def __init__(self, root: tk.Tk, x: int, y: int) -> None:
        self.flips: list[tuple[float, int]] = []
        self._root = root
        self._k = 0
        root.overrideredirect(True)
        root.attributes('-topmost', True)
        w, h = PROBE_SIZE
        root.geometry(f'{w}x{h}+{x}+{y}')
        self.canvas = tk.Canvas(root, width=w, height=h, highlightthickness=0)
        self.canvas.pack()
        self._flip()

    def _flip(self) -> None:
        r, g, b = PROBE_COLOURS[self._k % len(PROBE_COLOURS)]
        self.canvas.configure(bg=f'#{r:02x}{g:02x}{b:02x}')
        self._root.update_idletasks()
        self.flips.append((time.perf_counter(), self._k % len(PROBE_COLOURS)))
        self._k += 1
        self._root.after(int(FLIP_S * 1000), self._flip)

    def hwnd(self) -> int:
        return int(self._root.wm_frame(), 16)

    def latency_for(self, pixel_bgr: np.ndarray, seen_at: float) -> float | None:
        """Seconds from the matching flip to ``seen_at``, or None if the colour is not a probe colour."""
        k = _probe_index(pixel_bgr)
        if k is None:
            return None
        for flip_at, index in reversed(self.flips):
            if index == k and flip_at <= seen_at:
                return seen_at - flip_at
        return None


def _probe_index(pixel_bgr: np.ndarray) -> int | None:
    b, g, r = (int(v) for v in pixel_bgr[:3])
    for k, (pr, pg, pb) in enumerate(PROBE_COLOURS):
        if abs(r - pr) + abs(g - pg) + abs(b - pb) < 60:
            return k
    return None


class Tally:
    """Collects per-image measurements for one backend run."""

    def __init__(self, name: str) -> None:
        self.result = Result(name)
        self.costs: list[float] = []
        self.delays: list[float] = []
        self.cadence: list[float] = []
        self.latencies: list[float] = []
        self._last_digest: bytes | None = None
        self._last_timespan: int | None = None
        self._seen_probe: tuple[int, float] | None = None
        self.lock = threading.Lock()

    def image(self, view: np.ndarray, cost_s: float, arrived: float, timespan: int | None = None) -> None:
        with self.lock:
            self.result.images += 1
            self.costs.append(cost_s * 1000)
            small = view[::16, ::16]
            digest = small.tobytes()
            if digest != self._last_digest:
                self.result.unique += 1
                self._last_digest = digest
            if float(small.mean()) < BLACK_MEAN and float(small.std()) < BLACK_STD:
                self.result.black += 1
            self.result.frame_size = [int(view.shape[1]), int(view.shape[0])]
            if timespan is None:
                return
            self._timing(timespan, arrived)

    def _timing(self, timespan: int, arrived: float) -> None:
        delay = arrived - timespan / TICKS_PER_S
        if 0 <= delay < 2:  # same QPC clock: plausible; otherwise not comparable here
            self.delays.append(delay * 1000)
        if self._last_timespan is not None and timespan > self._last_timespan:
            self.cadence.append((timespan - self._last_timespan) / TICKS_PER_S * 1000)
        self._last_timespan = timespan

    def probe(self, probe: Probe, pixel: np.ndarray, seen_at: float) -> None:
        """Record latency once per probe colour change."""
        k = _probe_index(pixel)
        if k is None or (self._seen_probe and self._seen_probe[0] == k):
            return
        self._seen_probe = (k, seen_at)
        latency = probe.latency_for(pixel, seen_at)
        if latency is not None and latency < 1.0:
            self.latencies.append(latency * 1000)

    def finish(self, seconds: float, cpu_s: float) -> Result:
        r = self.result
        r.seconds = round(seconds, 2)
        r.images_per_s = round(r.images / seconds, 1) if seconds else 0.0
        r.unique_per_s = round(r.unique / seconds, 1) if seconds else 0.0
        r.cadence_ms_p50 = _pct(self.cadence, 0.5)
        r.capture_to_callback_ms_p50 = _pct(self.delays, 0.5)
        r.capture_to_callback_ms_p95 = _pct(self.delays, 0.95)
        r.cost_ms_p50 = _pct(self.costs, 0.5)
        r.cost_ms_p95 = _pct(self.costs, 0.95)
        r.cpu_pct = round(cpu_s / seconds * 100, 1) if seconds else None
        r.probe_latency_ms_p50 = _pct(self.latencies, 0.5)
        r.probe_latency_ms_p95 = _pct(self.latencies, 0.95)
        r.probe_samples = len(self.latencies)
        return r


# -- backends ---------------------------------------------------------------


def _probe_pixel_from_screen(frame: np.ndarray, probe_xy: tuple[int, int], origin: tuple[int, int]) -> np.ndarray | None:
    x, y = probe_xy[0] - origin[0], probe_xy[1] - origin[1]
    if 0 <= y < frame.shape[0] and 0 <= x < frame.shape[1]:
        return frame[y, x]
    return None


def run_wgc(tally: Tally, seconds: float, *, hwnd: int | None, crop: tuple[int, int, int, int] | None,
            full_copy: bool, probe: Probe | None, probe_xy: tuple[int, int] | None) -> None:
    """WGC via windows-capture: monitor 1 (hwnd None) or a window."""
    from windows_capture import WindowsCapture  # noqa: PLC0415 - optional dependency

    if hwnd is None:
        capture = WindowsCapture(cursor_capture=False, draw_border=False, monitor_index=1)
    else:
        capture = WindowsCapture(cursor_capture=False, draw_border=False, window_hwnd=hwnd)

    @capture.event
    def on_frame_arrived(frame, control):  # noqa: ANN001
        arrived = time.perf_counter()
        buf = frame.frame_buffer
        start = time.perf_counter()
        if full_copy or crop is None:
            view = buf.copy()
        else:
            left, top, w, h = crop
            view = buf[max(top, 0):top + h, max(left, 0):left + w].copy()
        tally.image(view, time.perf_counter() - start, arrived, frame.timespan)
        if probe is not None and probe_xy is not None:
            pixel = _probe_pixel_from_screen(buf, probe_xy, (0, 0))
            if pixel is not None:
                tally.probe(probe, pixel, arrived)

    @capture.event
    def on_closed():
        pass

    control = capture.start_free_threaded()
    time.sleep(seconds)
    control.stop()


def run_mss(tally: Tally, seconds: float, rect: tuple[int, int, int, int], probe: Probe | None,
            probe_rect: tuple[int, int, int, int] | None) -> None:
    """GDI BitBlt via mss, polled as fast as it goes."""
    import mss  # noqa: PLC0415

    left, top, w, h = rect
    region = {'left': left, 'top': top, 'width': w, 'height': h}
    deadline = time.perf_counter() + seconds
    with mss.mss() as sct:
        while time.perf_counter() < deadline:
            start = time.perf_counter()
            view = np.asarray(sct.grab(region))
            done = time.perf_counter()
            tally.image(view, done - start, done)
            if probe is None or probe_rect is None:
                continue
            pl, pt, pw, ph = probe_rect
            shot = np.asarray(sct.grab({'left': pl + pw // 2, 'top': pt + ph // 2, 'width': 1, 'height': 1}))
            tally.probe(probe, shot[0, 0], time.perf_counter())
            time.sleep(POLL_S)


def run_dxgi(tally: Tally, seconds: float, crop: tuple[int, int, int, int]) -> None:
    """DXGI desktop duplication via windows-capture, if this machine allows it."""
    from windows_capture import DxgiDuplicationSession  # type: ignore[attr-defined]  # noqa: PLC0415

    session = DxgiDuplicationSession(1)
    left, top, w, h = crop
    deadline = time.perf_counter() + seconds
    while time.perf_counter() < deadline:
        frame = session.acquire_frame(timeout_ms=50)
        if frame is None:
            continue
        arrived = time.perf_counter()
        start = time.perf_counter()
        view = frame.to_numpy(copy=False)[max(top, 0):top + h, max(left, 0):left + w].copy()
        tally.image(view, time.perf_counter() - start, arrived)


# -- orchestration ----------------------------------------------------------


def measure(name: str, seconds: float, fn) -> Result:  # noqa: ANN001
    tally = Tally(name)
    cpu0, t0 = time.process_time(), time.perf_counter()
    try:
        fn(tally)
    except Exception as exc:  # noqa: BLE001 - a backend failing is a result, not a crash
        tally.result.ok = False
        tally.result.error = f'{type(exc).__name__}: {exc}'[:200]
    return tally.finish(time.perf_counter() - t0, time.process_time() - cpu0)


def run_all(seconds: float, probe: Probe, probe_rect: tuple[int, int, int, int], game: int | None) -> list[Result]:
    probe_xy = (probe_rect[0] + probe_rect[2] // 2, probe_rect[1] + probe_rect[3] // 2)
    results = []
    game_rect = client_rect(game) if game else None
    if game_rect:
        gl, gt, _, _ = game_rect
        mm = (gl + MINIMAP_RECT[0], gt + MINIMAP_RECT[1], MINIMAP_RECT[2], MINIMAP_RECT[3])
        results.append(measure('wgc_monitor_full', seconds, lambda t: run_wgc(
            t, seconds, hwnd=None, crop=game_rect, full_copy=True, probe=probe, probe_xy=probe_xy)))
        results.append(measure('wgc_monitor_crop', seconds, lambda t: run_wgc(
            t, seconds, hwnd=None, crop=game_rect, full_copy=False, probe=probe, probe_xy=probe_xy)))
        results.append(measure('wgc_window', seconds, lambda t: run_wgc(
            t, seconds, hwnd=game, crop=None, full_copy=True, probe=None, probe_xy=None)))
        results.append(measure('mss_client', seconds, lambda t: run_mss(t, seconds, game_rect, probe, probe_rect)))
        results.append(measure('mss_minimap', seconds, lambda t: run_mss(t, seconds, mm, None, None)))
        results.append(measure('dxgi', seconds, lambda t: run_dxgi(t, seconds, game_rect)))
    results.append(measure('wgc_window_probe', seconds, lambda t: run_wgc(
        t, seconds, hwnd=probe.hwnd(), crop=None, full_copy=True, probe=probe, probe_xy=(
            PROBE_SIZE[0] // 2, PROBE_SIZE[1] // 2))))
    return results


def format_table(results: list[Result]) -> list[str]:
    head = (f"{'backend':18} {'img/s':>6} {'uniq/s':>6} {'cad ms':>6} {'cap->cb p50/p95':>16} "
            f"{'cost p50/p95':>13} {'cpu%':>5} {'probe p50/p95 (n)':>18} {'black':>5} error")
    lines = [head]
    for r in results:
        lines.append(
            f"{r.backend:18} {r.images_per_s:6.1f} {r.unique_per_s:6.1f} {_s(r.cadence_ms_p50):>6} "
            f"{_s(r.capture_to_callback_ms_p50) + '/' + _s(r.capture_to_callback_ms_p95):>16} "
            f"{_s(r.cost_ms_p50) + '/' + _s(r.cost_ms_p95):>13} {_s(r.cpu_pct):>5} "
            f"{_s(r.probe_latency_ms_p50) + '/' + _s(r.probe_latency_ms_p95) + f' ({r.probe_samples})':>18} "
            f"{r.black:5d} {r.error}"
        )
    return lines


def _s(value: float | None) -> str:
    return '-' if value is None else f'{value:g}'


BENCH_ENV = 'FUNKYTOWN_CAPTURE_BENCH'
_launched = False


def launch_once_if_requested(log=print) -> bool:  # noqa: ANN001
    """Run this benchmark once, in its own process, when FUNKYTOWN_CAPTURE_BENCH is set.

    Called by the capture loop once the character is in game; the child's
    output is copied into the bot's log (so /logs shows it on a headless VM).
    """
    global _launched
    import os  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    import sys  # noqa: PLC0415

    if _launched or not os.environ.get(BENCH_ENV, '').strip():
        return False
    _launched = True
    seconds = os.environ.get(BENCH_ENV, '').strip()
    seconds = seconds if seconds.replace('.', '', 1).isdigit() and float(seconds) > 1 else '8'

    def run() -> None:
        log(f'[CaptureBench] starting ({seconds} s per backend, separate process)')
        cmd = [sys.executable, '-m', 'src.modules.capture_bench', '--seconds', seconds]
        try:
            child = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log(f'[CaptureBench] failed: {exc}')
            return
        for line in (child.stdout + child.stderr).splitlines():
            log(line if line.startswith('[CaptureBench]') else f'[CaptureBench] {line}')

    threading.Thread(target=run, daemon=True, name='capture-bench').start()
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description='Capture benchmark (see the module docstring).')
    parser.add_argument('--seconds', type=float, default=8.0)
    parser.add_argument('--json', default='')
    args = parser.parse_args()

    dpi = set_dpi_awareness()
    game = find_game_window()
    screen_w = user32.GetSystemMetrics(0)
    root = tk.Tk()
    probe_x, probe_y = screen_w - PROBE_SIZE[0] - 20, 20
    probe = Probe(root, probe_x, probe_y)
    probe_rect = (probe_x, probe_y, PROBE_SIZE[0], PROBE_SIZE[1])
    out: dict = {'dpi_awareness': dpi, 'screen': [screen_w, user32.GetSystemMetrics(1)],
                 'game_client': list(client_rect(game)) if game else None}

    def work() -> None:
        time.sleep(0.5)
        results = run_all(args.seconds, probe, probe_rect, game)
        out['results'] = [asdict(r) for r in results]
        print(f"[CaptureBench] dpi={dpi} screen={out['screen']} game_client={out['game_client']}", flush=True)
        for line in format_table(results):
            print(f'[CaptureBench] {line}', flush=True)
        print('[CaptureBench] json ' + json.dumps(out), flush=True)
        if args.json:
            with open(args.json, 'w', encoding='utf-8') as fh:
                json.dump(out, fh, indent=1)
        root.after(0, root.destroy)

    threading.Thread(target=work, daemon=True).start()
    root.mainloop()


if __name__ == '__main__':
    main()
