"""What the watchers cost the capture and the bot loop, against the same without them.

Run by hand, never by CI or pytest: ``python packages/agent/benchmarks/measure_watchers.py``. It
takes about 40 s and opens no window, no port and no input, and only reads the desktop: a made capture
gives recorded game frames 30 times a second to a whole agent whose API is not started.
"""

from __future__ import annotations

import sys
import tempfile
import threading
import time
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np
from maple_agent.bootstrap import AppContext, Given, Outside, build_context
from maple_agent.folders import DataFolder, installation
from maple_agent.settings import AgentSettings, WatchersSection
from maple_core.logging import RingBufferHandler
from maple_core.secrets import SecretResolver
from maple_core.timing import SYSTEM_CLOCK, Deadline, wait_until
from maple_vision.capture.backend import ClientGeometry, FakeBackend
from maple_vision.capture.stats import P50, P95, percentile
from maple_vision.frames import Frame

FRAMES_PER_S = 30
MINIMAP_ROWS, MINIMAP_COLUMNS = 170, 270
WAIT_S = 10.0  # for the capture to begin
MEASURE_S = 12.0  # longer than one window of the turns' figures
PICTURES = ("starburst_neg_effects1.jpg", "starburst_neg_effects2.jpg", "starburst_neg_effects3.jpg")


class Published:
    """The last tracker on the capture worker: how old each frame is once every other has seen it."""

    def __init__(self) -> None:
        self.ages_ms: list[float] = []

    def on_frame(self, frame: Frame, _session: int) -> None:
        self.ages_ms.append((SYSTEM_CLOCK.now() - frame.captured_at) * 1000)

    def on_idle(self, *, capturing: bool) -> None:
        pass


def pictures() -> list[np.ndarray]:
    folder = installation() / "tests" / "fixtures" / "lie_detector"
    images = [cv2.imread(str(folder / name)) for name in PICTURES]
    if any(image is None for image in images):
        raise FileNotFoundError(f"not all of {PICTURES} are in {folder}")
    for image in images:
        image[:MINIMAP_ROWS, :MINIMAP_COLUMNS] = 0  # no player: the dear case, in which the lost game looks at screens
    return [cv2.cvtColor(image, cv2.COLOR_BGR2BGRA) for image in images]


class Looks:
    """Writes down when one watcher begins to look."""

    def __init__(self, context: AppContext, name: str) -> None:
        [eye] = [eye for eye in context.watchers._eyes if eye.plan.name == name]
        self._look, self.began = eye.look, []
        eye.look = self.look

    def look(self, *args: object) -> object:
        self.began.append(SYSTEM_CLOCK.now())
        return self._look(*args)

    def gaps_ms(self) -> list[float]:
        return [(after - before) * 1000 for before, after in pairwise(self.began)]


def agent(folder: Path, source: FakeBackend, *, watching: bool) -> AppContext:
    names = WatchersSection.model_fields
    settings = AgentSettings(watchers=WatchersSection(**dict.fromkeys(names, watching)))
    outside = Outside(open_capture=lambda _title: source, secrets=lambda _root: SecretResolver([]))
    return build_context(Given(settings, DataFolder(folder), RingBufferHandler()), outside)


def feed(source: FakeBackend, stop: threading.Event) -> int:
    """Hand out an image every 1/30 s until stopped; how many."""
    images, sent, began = pictures(), 0, time.perf_counter()
    while not stop.is_set():
        source.emit(images[sent % len(images)].copy(), SYSTEM_CLOCK.now())
        sent += 1
        time.sleep(max(0.0, began + sent / FRAMES_PER_S - time.perf_counter()))
    return sent


def run(*, watching: bool) -> None:
    source, stop, published = FakeBackend(ClientGeometry(1366, 768)), threading.Event(), Published()
    with tempfile.TemporaryDirectory() as folder:
        context = agent(Path(folder), source, watching=watching)
        context.capture._trackers = (*context.capture._trackers, published)
        sent: list[int] = []
        death = Looks(context, "death") if watching else None
        feeder = threading.Thread(target=lambda: sent.append(feed(source, stop)))
        context.capture.start()
        wait_until(lambda: context.capture.backend_name != "none", Deadline.after(WAIT_S))
        context.bot.start()
        context.watchers.start()
        feeder.start()
        cpu, began = time.process_time(), time.perf_counter()
        time.sleep(MEASURE_S)
        used = (time.process_time() - cpu) / (time.perf_counter() - began)
        stop.set()
        feeder.join(5)
        context.bot.stop(5)
        context.watchers.stop(5)
        context.capture.stop(5)
    turns, passes = context.bot.times.figures, context.watchers.pass_figures
    ages = published.ages_ms
    say(f"watchers {'on' if watching else 'off'}: one core {used:.0%} busy, the images' making included")
    say(
        f"  images {sent[0]}, published {len(ages)}, "
        f"age p50 {percentile(ages, P50):.1f} p95 {percentile(ages, P95):.1f} ms"
    )
    say(f"  bot turns {turns.turns_per_s}/s, p50 {turns.p50_ms} p95 {turns.p95_ms} longest {turns.longest_ms} ms")
    if watching:
        say(f"  passes {passes.turns_per_s}/s, p50 {passes.p50_ms} p95 {passes.p95_ms} longest {passes.longest_ms} ms")
    if death is not None:
        gaps = death.gaps_ms()
        middle, late = percentile(gaps, P50), percentile(gaps, P95)
        say(f"  between two looks of death p50 {middle:.0f} p95 {late:.0f} longest {max(gaps):.0f} ms")
    for facts in context.watchers.facts:
        own = facts.figures
        say(f"    {facts.name}: {own.turns_per_s}/s, p50 {own.p50_ms} p95 {own.p95_ms} longest {own.longest_ms} ms")


def say(text: str) -> None:
    sys.stdout.write(f"{text}\n")
    sys.stdout.flush()


if __name__ == "__main__":
    run(watching=False)
    run(watching=True)
