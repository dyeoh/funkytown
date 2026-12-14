"""The capture loop's per-minute statistics window."""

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
