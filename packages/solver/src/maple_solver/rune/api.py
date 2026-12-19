"""The rune service's HTTP API, as a client: a crop in, the arrow directions out.

This is the service the legacy bot has always called (``POST <base_url>/predict``
with ``{"image": <base64 PNG>}``, answered with ``{"prediction": "udlr"}``), not
the ``maple_contracts.solver.v1`` route, which nothing serves yet.

Every way the call can fail is an ``ApiReading`` with no directions and an
``ApiFailure``; the caller decides what to say about it. Ported from the legacy
``src/modules/rune_solver.py`` (``_solve_api``), which the parity tests hold it
to, including one thing that is not caught there either: a prediction that is
not a string or a list (a number, say) raises ``TypeError`` out of ``read``.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Protocol

import cv2
import requests
from maple_core.logging import get_logger
from numpy.typing import NDArray

log = get_logger(__name__)

PREDICT_PATH = "/predict"
CONNECT_TIMEOUT_S = 3.0  # a service that is not there fails fast
READ_TIMEOUT_S = 10.0
DIRECTIONS = MappingProxyType({"u": "up", "d": "down", "l": "left", "r": "right"})


class ApiFailure(StrEnum):
    """Why the service gave no directions."""

    NO_CROP = "no_crop"  # there was no picture to send
    ENCODE_FAILED = "encode_failed"  # OpenCV could not make a PNG of it
    PAYLOAD_FAILED = "payload_failed"  # the picture could not be converted (wrong shape or type)
    TIMEOUT = "timeout"
    CONNECTION_FAILED = "connection_failed"  # refused, unreachable, or a broken connection
    HTTP_ERROR = "http_error"  # an answer with a 4xx or 5xx status
    REQUEST_FAILED = "request_failed"  # any other failure of the request
    NOT_JSON = "not_json"
    NO_PREDICTION = "no_prediction"  # JSON without a "prediction"
    EMPTY_PREDICTION = "empty_prediction"
    BAD_REPLY = "bad_reply"  # JSON of a shape the reply cannot be read from


@dataclass(frozen=True)
class ApiReading:
    """What the service said: the directions, or why there are none.

    ``prediction`` is the service's prediction as text once the reply has one
    (the legacy bot printed it, also when it was empty); ``detail`` is the text
    of the error where there was one.
    """

    directions: tuple[str, ...]
    failure: ApiFailure | None = None
    detail: str = ""
    prediction: str | None = None


@dataclass(frozen=True)
class RuneApiSettings:
    """Where the service is and how long to wait for it.

    ``base_url`` is asked on every read, so a changed setting counts from the next rune.
    """

    base_url: Callable[[], str]
    connect_timeout_s: float = CONNECT_TIMEOUT_S
    read_timeout_s: float = READ_TIMEOUT_S


class Post(Protocol):
    """``requests.post`` as far as the client uses it."""

    def __call__(self, url: str, *, json: Any, timeout: tuple[float, float]) -> requests.Response:
        """Send ``json`` to ``url``."""
        ...


class RuneApiClient:
    """Asks the rune service for the arrows in a crop."""

    def __init__(self, settings: RuneApiSettings, *, post: Post | None = None) -> None:
        self.settings = settings
        self._post = post

    def read(self, crop: NDArray[Any] | None) -> ApiReading:
        """The directions the service reads in ``crop`` (in the capture's BGR order), left to right."""
        if crop is None:
            return ApiReading((), ApiFailure.NO_CROP)
        payload = _payload(crop)
        if isinstance(payload, ApiReading):
            return payload
        reply = self._send(payload)
        if isinstance(reply, ApiReading):
            return reply
        return _answer(reply)

    def _send(self, payload: dict[str, str]) -> requests.Response | ApiReading:
        post = self._post or requests.post
        timeout = (self.settings.connect_timeout_s, self.settings.read_timeout_s)
        reply: requests.Response | None = None
        try:
            reply = post(self.settings.base_url() + PREDICT_PATH, json=payload, timeout=timeout)
            reply.raise_for_status()
        except requests.exceptions.Timeout:
            failed = ApiReading((), ApiFailure.TIMEOUT)
        except requests.exceptions.ConnectionError:
            failed = ApiReading((), ApiFailure.CONNECTION_FAILED)
        except requests.exceptions.HTTPError as error:
            failed = ApiReading((), ApiFailure.HTTP_ERROR, str(error))
        except Exception as error:  # legacy turns any failure of the request into no answer
            log.exception("solver.rune_api_request_failed")
            failed = ApiReading((), ApiFailure.REQUEST_FAILED, str(error))
        else:
            return reply
        if reply is not None:
            reply.close()  # a refused reply (HTTP 500) still holds its connection
        return failed


def _payload(crop: NDArray[Any]) -> dict[str, str] | ApiReading:
    """The request body: the crop as a base64 PNG, in RGB as the service wants it."""
    try:
        picture = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        success, png = cv2.imencode(".png", picture)
        if not success:
            return ApiReading((), ApiFailure.ENCODE_FAILED)
        return {"image": base64.b64encode(png.tobytes()).decode("utf-8")}
    except cv2.error as error:
        return ApiReading((), ApiFailure.PAYLOAD_FAILED, str(error))
    except Exception as error:  # legacy turns any failure here into no answer
        log.exception("solver.rune_api_payload_failed")
        return ApiReading((), ApiFailure.PAYLOAD_FAILED, str(error))


def _answer(reply: requests.Response) -> ApiReading:
    """The directions in the service's reply. The reply is closed afterwards."""
    try:
        data: Any = json.loads(reply.text)
        if "prediction" not in data:
            return ApiReading((), ApiFailure.NO_PREDICTION)
        prediction: Any = data["prediction"]
        shown = str(prediction)
        if not prediction:
            return ApiReading((), ApiFailure.EMPTY_PREDICTION, prediction=shown)
    except json.JSONDecodeError as error:
        return ApiReading((), ApiFailure.NOT_JSON, str(error))
    except TypeError as error:  # JSON that is not an object, e.g. a number or a string
        return ApiReading((), ApiFailure.BAD_REPLY, str(error))
    except Exception as error:  # legacy turns any reply it cannot read into no answer
        log.exception("solver.rune_api_reply_failed")
        return ApiReading((), ApiFailure.BAD_REPLY, str(error))
    finally:
        reply.close()
    return ApiReading(tuple(DIRECTIONS[letter] for letter in prediction if letter in DIRECTIONS), prediction=shown)
