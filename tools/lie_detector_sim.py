"""Closed-loop test of the Lie Detector solver against bubut's simulator.

Start the sim (bubut repo), then this (funkytown repo):

    uv run python -m lie_detector.sim.play --variant captcha_v255
    python -m tools.lie_detector_sim --rounds 10

It captures the sim window's 1366x768 client area, runs the same detector
and solver the Notifier uses, and the solver clicks and types through the
real input path (Interception). Each round is recorded to logs/captcha/ like
a live one; the sim prints PASS/FAIL per round.
"""

import argparse
import threading
import time

import mss
import numpy as np
import win32gui

from src.common import config
from src.detection.lie_detector import CaptchaDetector
from src.game.lie_detector import lie_detector_solver

WINDOW_TITLE = 'LieDetectorSim'
CAPTURE_FPS = 20
CHECK_EVERY_S = 0.15
WINDOW_WAIT_S = 30.0


class SimCapture:
    """Stands in for config.capture: ``frame`` (BGR) and ``window`` (client rect on screen)."""

    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.frame = None
        self.window = self._client_rect()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _client_rect(self):
        left, top = win32gui.ClientToScreen(self.hwnd, (0, 0))
        _l, _t, right, bottom = win32gui.GetClientRect(self.hwnd)
        return {'left': left, 'top': top, 'width': right, 'height': bottom}

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        with mss.mss() as sct:
            while not self._stop.is_set():
                self.window = self._client_rect()
                shot = np.asarray(sct.grab(self.window))
                self.frame = np.ascontiguousarray(shot[:, :, :3])
                time.sleep(1 / CAPTURE_FPS)


def _find_window():
    end = time.perf_counter() + WINDOW_WAIT_S
    while time.perf_counter() < end:
        hwnd = win32gui.FindWindow(None, WINDOW_TITLE)
        if hwnd:
            return hwnd
        time.sleep(0.5)
    raise SystemExit(f"no '{WINDOW_TITLE}' window; start the bubut sim first")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--rounds', type=int, default=5)
    args = parser.parse_args()

    capture = SimCapture(_find_window())
    config.capture = capture
    capture.start()
    detector = CaptchaDetector()
    results = []
    try:
        while len(results) < args.rounds:
            frame = capture.frame
            if frame is None or not detector.update(frame):
                time.sleep(CHECK_EVERY_S)
                continue
            print(f"[sim] panel at {detector.last_loc} (score {detector.last_score:.2f})")
            passed = lie_detector_solver.solve(frame, detector.last_loc)
            results.append(passed)
            print(f"[sim] round {len(results)}: solver says {'passed' if passed else 'failed'}")
    finally:
        capture.stop()
    print(f"[sim] solver reported {sum(results)}/{len(results)} passed (the sim window has the ground truth)")


if __name__ == '__main__':
    main()
