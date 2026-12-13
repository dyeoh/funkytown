"""Recorded frames: the folder format, and a backend that plays one back.

A recording is a folder of lossless PNG frames plus ``frames.jsonl``, one line
per frame with its sequence number, capture time and file name. Lossless
matters: JPEG frames score about 0.1 lower in the edge detectors.

A folder is written under a temporary name and renamed when it is complete,
so a half-written folder is never mistaken for a recording.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import cv2
from maple_core.errors import AbortedError
from maple_core.timing import SYSTEM_CLOCK, AbortToken, Clock, sleep

from ..frames import Frame, Image, as_image
from .backend import BackendState, ClientGeometry, RawImage, Sink

INDEX = "frames.jsonl"
PARTIAL_SUFFIX = ".tmp"
FRAME_NAME = "{seq:06d}.png"
OPAQUE = 255
REPLAY_NAME = "replay"
JOIN_TIMEOUT_S = 5.0


class FrameFolderError(ValueError):
    """A frame folder is missing, incomplete or unreadable."""


@dataclass(frozen=True, slots=True)
class RecordedFrame:
    """One line of a recording's index."""

    seq: int
    captured_at: float
    path: Path


class FrameFolderWriter:
    """Writes frames into ``<folder>.tmp`` and renames it to ``<folder>`` on ``close``."""

    def __init__(self, folder: Path) -> None:
        if folder.exists():
            raise FrameFolderError(f"{folder} already exists")
        self._final = folder
        self._partial = folder.with_name(folder.name + PARTIAL_SUFFIX)
        self._partial.mkdir(parents=True, exist_ok=False)
        self._index = (self._partial / INDEX).open("w", encoding="utf-8", newline="\n")
        self.frames = 0

    def add(self, frame: Frame) -> None:
        """Save ``frame`` and add it to the index."""
        name = FRAME_NAME.format(seq=frame.seq)
        if not cv2.imwrite(str(self._partial / name), frame.image):
            raise FrameFolderError(f"could not write {name}")
        width, height = frame.client_size
        line = {"seq": frame.seq, "captured_at": frame.captured_at, "file": name, "width": width, "height": height}
        self._index.write(json.dumps(line) + "\n")
        self.frames += 1

    def close(self) -> Path:
        """Finish the recording; returns its final folder."""
        if not self._index.closed:
            self._index.close()
            self._partial.rename(self._final)
        return self._final

    def __enter__(self) -> Self:
        """Return the open writer."""
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        """Finish the recording, also after an error: what was written is still a valid recording."""
        self.close()


def read_index(folder: Path) -> list[RecordedFrame]:
    """The frames of the recording in ``folder``, in recorded order."""
    index = folder / INDEX
    if not index.is_file():
        raise FrameFolderError(f"{folder} has no {INDEX} (not a finished recording)")
    frames: list[RecordedFrame] = []
    for number, text in enumerate(index.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            line: dict[str, Any] = json.loads(text)
            frames.append(RecordedFrame(int(line["seq"]), float(line["captured_at"]), folder / str(line["file"])))
        except (ValueError, KeyError, TypeError) as error:
            raise FrameFolderError(f"{index}:{number}: {error}") from error
    return frames


def read_image(recorded: RecordedFrame) -> Image:
    """The BGR image of one recorded frame."""
    image = cv2.imread(str(recorded.path), cv2.IMREAD_COLOR)
    if image is None:
        raise FrameFolderError(f"could not read {recorded.path}")
    return as_image(image)


def read_frames(folder: Path) -> Iterator[Frame]:
    """The recording as frames, with their recorded sequence numbers and capture times."""
    for recorded in read_index(folder):
        yield Frame(read_image(recorded), recorded.seq, recorded.captured_at)


class ReplayBackend:
    """Plays a recording to the sink with the spacing it was recorded with.

    Capture times are moved so the first frame is "now" on ``clock``. With a
    ``FakeClock`` the waits advance the clock, so a test plays a recording
    instantly and deterministically through ``play``.
    """

    name = REPLAY_NAME

    def __init__(self, folder: Path, clock: Clock = SYSTEM_CLOCK) -> None:
        self._recorded = read_index(folder)
        self._clock = clock
        self._abort = AbortToken()
        self._thread: threading.Thread | None = None
        self._geometry: ClientGeometry | None = None
        self.finished = False

    def play(self, sink: Sink) -> None:
        """Deliver every frame, in order, waiting between them as recorded. Blocks until done."""
        if not self._recorded:
            self.finished = True
            return
        started = self._clock.now()
        first = self._recorded[0].captured_at
        for recorded in self._recorded:
            due = started + (recorded.captured_at - first)
            sleep(max(0.0, due - self._clock.now()), self._abort, self._clock)
            image = read_image(recorded)
            self._geometry = ClientGeometry(width=image.shape[1], height=image.shape[0])
            sink(RawImage(as_image(cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)), due))
        self.finished = True

    def start(self, sink: Sink) -> None:
        """Play on a thread of its own."""
        self._thread = threading.Thread(target=self._play_quietly, args=(sink,), name="capture-replay", daemon=True)
        self._thread.start()

    def _play_quietly(self, sink: Sink) -> None:
        try:
            self.play(sink)
        except AbortedError:
            self.finished = True

    def poll(self) -> BackendState:
        """Closed once every frame has been delivered."""
        return BackendState(self._geometry, closed=self.finished, delivering=not self.finished)

    def stop(self) -> None:
        """Stop playing."""
        self._abort.fire("replay stopped")
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(JOIN_TIMEOUT_S)
