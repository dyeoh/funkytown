"""Solver API v1: the wire format of central mode (ADR-0008).

Solvers are a library inside the agent (local mode). This API is what an
agent in central mode calls on the host; only the rune route is built.

Three protocols:

1. Single-frame request/response: multipart PNG in, JSON out (rune,
   lie-detector classify, captcha OCR, clicker target).
2. Clip: a short timestamped frame sequence in, one answer per turn out
   (Violetta shell tracking).
3. Real-time tracking (figure) runs inside the agent at 25-40 Hz; it has no
   endpoint here. The solver package still owns its code and evaluation.

Coordinates are client-area pixels of the frame that was sent.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field

from ..common import ClientBox, ClientPoint, Contract

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


class ModelStamp(Contract):
    """Every solver response says which model produced it and how long it took."""

    model_id: str
    model_version: str
    latency_ms: float


class RuneArrow(StrEnum):
    """Direction of one rune arrow, left to right."""

    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"


class RunePrediction(ModelStamp):
    """``POST /v1/rune/predict``."""

    arrows: list[RuneArrow]
    confidence: Confidence


class LieDetectorVariant(StrEnum):
    """Variants found in the MSEA client data (assets/liedetector/MANIFEST.md)."""

    VIOLETTA = "violetta"
    FIGURE = "figure"
    CLICKER = "clicker"  # 5-click starburst window (precedes captcha)
    CAPTCHA = "captcha"
    SOUND = "sound"  # unsupported: escalate
    WEB = "web"  # unsupported: escalate
    NONE = "none"


class ClassifyResult(ModelStamp):
    """``POST /v1/liedetector/classify``."""

    variant: LieDetectorVariant
    confidence: Confidence
    window: ClientBox | None = None


class CaptchaResult(ModelStamp):
    """``POST /v1/liedetector/captcha``: text to type (lowercase in MSEA)."""

    text: str
    confidence: Confidence
    char_confidence: list[Confidence] = []
    input_point: ClientPoint | None = None  # click here to focus the input


class ClickerResult(ModelStamp):
    """``POST /v1/liedetector/clicker``: where the 5-click window is now."""

    found: bool
    target: ClientBox | None = None
    clicks_remaining: int | None = None
    confidence: Confidence = 0.0


class ViolettaFrame(Contract):
    """One frame reference inside a clip request (pixels travel as multipart parts)."""

    part: str  # multipart field name
    t: float  # seconds since the clip started


class ViolettaRequest(Contract):
    """``POST /v1/liedetector/violetta`` metadata (frames as multipart JPEG parts)."""

    frames: list[ViolettaFrame]
    stage: ClientBox | None = None


class ViolettaResult(ModelStamp):
    """Slot (0-3) holding the made-up Violetta after each shuffle turn."""

    slots: list[Annotated[int, Field(ge=0, le=3)]]
    confidence: Confidence


class ModelInfo(Contract):
    """``GET /v1/models`` entry."""

    model_id: str
    version: str
    sha256: str
    device: Literal["cpu", "cuda"]
    loaded: bool


class SolverHealth(Contract):
    """``GET /v1/health``."""

    ok: bool
    models: list[ModelInfo] = []
