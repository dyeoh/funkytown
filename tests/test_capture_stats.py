"""Capture stats window and the one-shot capture benchmark launcher."""

from src.modules import capture_bench
from src.modules.capture_stats import CaptureStats


class _Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_reports_rates_and_image_age_once_a_window():
    clock, lines = _Clock(), []
    stats = CaptureStats(report_every_s=10, clock=clock, log=lines.append)
    for i in range(600):                      # 60 ticks/s for 10 s
        stats.tick()
        if i % 4 == 0:                        # a new image every 4th tick: 15 images/s
            stats.image(clock.t - 0.08)       # 80 ms old when processed
            stats.sample()
        clock.t += 1 / 60
    clock.t = 110.0                           # exactly one 10 s window (no float drift)
    assert stats.maybe_report('wgc')
    snap = stats.snapshot
    assert snap['ticks_per_s'] == 60.0 and snap['images_per_s'] == 15.0 and snap['samples_per_s'] == 15.0
    assert snap['age_ms_p50'] == 80.0
    assert lines and lines[0].startswith('[Capture] stats (wgc)')
    assert not stats.maybe_report('wgc')      # a new window started


def test_bench_does_nothing_without_the_env(monkeypatch):
    monkeypatch.delenv(capture_bench.BENCH_ENV, raising=False)
    monkeypatch.setattr(capture_bench, '_launched', False)
    assert capture_bench.launch_once_if_requested(log=lambda line: None) is False


def test_bench_launches_once_and_logs_the_child_output(monkeypatch):
    import subprocess
    import threading
    monkeypatch.setenv(capture_bench.BENCH_ENV, '5')
    monkeypatch.setattr(capture_bench, '_launched', False)
    calls, lines, done = [], [], threading.Event()

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout='[CaptureBench] wgc_window 60.0\n', stderr='')

    monkeypatch.setattr(subprocess, 'run', fake_run)

    def log(line):
        lines.append(line)
        if 'wgc_window' in line:
            done.set()

    assert capture_bench.launch_once_if_requested(log=log) is True
    assert capture_bench.launch_once_if_requested(log=log) is False   # once per process
    assert done.wait(5)
    assert calls[0][-2:] == ['--seconds', '5']
