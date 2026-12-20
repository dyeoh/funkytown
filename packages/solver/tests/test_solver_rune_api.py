"""The rune service client against a fake service on 127.0.0.1: every answer and every failure."""

from __future__ import annotations

import base64
import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np
import pytest
from maple_solver.rune.api import ApiFailure, ApiReading, RuneApiClient, RuneApiSettings

CROP_SHAPE = (228, 576, 3)
QUICK_S = 0.3  # read timeout for the slow-service test
SLOW_S = 3.0  # how long the slow service would take


class _Service(ThreadingHTTPServer):
    """A fake rune service: answers every POST with ``status`` and ``body`` after ``delay_s``."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.status = 200
        self.body = b'{"prediction": "udlr"}'
        self.delay_s = 0.0
        self.requests: list[tuple[str, dict]] = []
        self.release = threading.Event()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    server: _Service

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        self.server.requests.append((self.path, json.loads(self.rfile.read(length))))
        if self.server.delay_s:
            self.server.release.wait(self.server.delay_s)
        self.send_response(self.server.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.server.body)))
        self.end_headers()
        self.wfile.write(self.server.body)

    def log_message(self, *args):
        pass


@pytest.fixture
def service() -> Iterator[_Service]:
    server = _Service()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.release.set()
        server.shutdown()
        server.server_close()
        thread.join(5)


def _client(url: str, *, read_timeout_s: float = 5.0) -> RuneApiClient:
    return RuneApiClient(RuneApiSettings(base_url=lambda: url, connect_timeout_s=5.0, read_timeout_s=read_timeout_s))


def _crop() -> np.ndarray:
    crop = np.zeros(CROP_SHAPE, np.uint8)
    crop[..., 0] = 200  # blue in the capture's BGR order
    return crop


def test_a_good_answer_gives_the_directions_and_the_crop_goes_as_an_rgb_png(service):
    reading = _client(service.url).read(_crop())
    assert reading == ApiReading(("up", "down", "left", "right"), prediction="udlr")
    path, body = service.requests[0]
    assert path == "/predict"
    sent = cv2.imdecode(np.frombuffer(base64.b64decode(body["image"]), np.uint8), cv2.IMREAD_UNCHANGED)
    assert sent.shape == CROP_SHAPE
    assert sent[0, 0].tolist() == [0, 0, 200]  # cv2 decodes as it was written: the red channel is last


def test_letters_that_are_not_directions_are_dropped(service):
    service.body = b'{"prediction": "uxd?"}'
    assert _client(service.url).read(_crop()).directions == ("up", "down")


def test_fewer_than_four_arrows_are_given_as_they_are(service):
    service.body = b'{"prediction": "ul"}'
    assert _client(service.url).read(_crop()).directions == ("up", "left")


def test_a_list_prediction_is_read_letter_by_letter(service):
    service.body = b'{"prediction": ["r", "r", "up"]}'
    assert _client(service.url).read(_crop()).directions == ("right", "right")


@pytest.mark.parametrize(
    ("body", "failure", "prediction"),
    [
        (b'{"prediction": ""}', ApiFailure.EMPTY_PREDICTION, ""),
        (b'{"prediction": null}', ApiFailure.EMPTY_PREDICTION, "None"),
        (b'{"answer": "udlr"}', ApiFailure.NO_PREDICTION, None),
        (b"not json", ApiFailure.NOT_JSON, None),
        (b"5", ApiFailure.BAD_REPLY, None),
        (b'"my prediction"', ApiFailure.BAD_REPLY, None),
    ],
    ids=["empty", "null", "no_key", "not_json", "number", "string_with_the_word"],
)
def test_replies_without_directions_say_why(service, body, failure, prediction):
    service.body = body
    reading = _client(service.url).read(_crop())
    assert reading.directions == ()
    assert reading.failure is failure
    assert reading.prediction == prediction


def test_a_prediction_that_is_a_number_raises_as_in_legacy(service):
    service.body = b'{"prediction": 5}'
    with pytest.raises(TypeError):
        _client(service.url).read(_crop())


def test_a_server_error_is_an_http_error_with_its_text(service):
    service.status = 500
    reading = _client(service.url).read(_crop())
    assert reading.failure is ApiFailure.HTTP_ERROR
    assert "500" in reading.detail


def test_a_slow_service_times_out(service):
    service.delay_s = SLOW_S
    reading = _client(service.url, read_timeout_s=QUICK_S).read(_crop())
    assert reading == ApiReading((), ApiFailure.TIMEOUT)


def test_a_refused_connection_is_a_connection_failure():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    reading = _client(f"http://127.0.0.1:{port}").read(_crop())
    assert reading == ApiReading((), ApiFailure.CONNECTION_FAILED)


def test_an_address_that_cannot_be_asked_is_a_request_failure():
    reading = _client("not a url").read(_crop())
    assert reading.failure is ApiFailure.REQUEST_FAILED
    assert reading.detail


def test_an_address_setting_that_raises_is_a_request_failure():
    def broken() -> str:
        raise KeyError("rune_solver.base_url")

    reading = RuneApiClient(RuneApiSettings(base_url=broken)).read(_crop())
    assert reading.failure is ApiFailure.REQUEST_FAILED


def test_the_address_is_asked_on_every_read(service):
    urls = [service.url, "http://127.0.0.1:1"]
    seen = []

    def base_url() -> str:
        seen.append(urls[len(seen)])
        return seen[-1]

    client = RuneApiClient(RuneApiSettings(base_url=base_url, connect_timeout_s=0.5))
    assert client.read(_crop()).failure is None
    client.read(_crop())
    assert seen == urls


def test_no_crop_sends_nothing(service):
    assert _client(service.url).read(None) == ApiReading((), ApiFailure.NO_CROP)
    assert service.requests == []


@pytest.mark.parametrize(
    "crop",
    [np.zeros((228, 576), np.uint8), np.zeros((228, 576, 4), np.uint8), np.full((20, 40, 3), np.nan, np.float32)],
    ids=["gray", "four_channels", "nan"],
)
def test_a_crop_opencv_can_convert_is_sent_with_three_channels(service, crop):
    assert _client(service.url).read(crop).directions == ("up", "down", "left", "right")
    sent = base64.b64decode(service.requests[0][1]["image"])
    assert cv2.imdecode(np.frombuffer(sent, np.uint8), cv2.IMREAD_UNCHANGED).shape[2] == 3


@pytest.mark.parametrize(
    "crop",
    [np.zeros((0, 0, 3), np.uint8), np.zeros((20, 40, 3), np.float64)],
    ids=["empty", "float64"],
)
def test_a_crop_opencv_cannot_convert_is_a_payload_failure_and_sends_nothing(service, crop):
    reading = _client(service.url).read(crop)
    assert reading.failure is ApiFailure.PAYLOAD_FAILED
    assert reading.detail
    assert service.requests == []


def test_an_encoder_that_says_no_is_an_encode_failure(service, monkeypatch):
    monkeypatch.setattr(cv2, "imencode", lambda ext, picture: (False, None))
    assert _client(service.url).read(_crop()) == ApiReading((), ApiFailure.ENCODE_FAILED)


def test_an_injected_post_is_used(service):
    calls = []

    def post(url, *, json, timeout):
        calls.append((url, timeout))
        import requests

        return requests.post(url, json=json, timeout=timeout)

    client = RuneApiClient(RuneApiSettings(base_url=lambda: service.url), post=post)
    assert client.read(_crop()).directions == ("up", "down", "left", "right")
    assert calls == [(service.url + "/predict", (3.0, 10.0))]


def test_a_connect_timeout_is_a_timeout_although_it_is_also_a_connection_error():
    import requests

    def post(url, *, json, timeout):
        raise requests.exceptions.ConnectTimeout("connect timed out")

    reading = RuneApiClient(RuneApiSettings(base_url=lambda: "http://127.0.0.1:1"), post=post).read(_crop())
    assert reading == ApiReading((), ApiFailure.TIMEOUT)


def test_a_refused_reply_is_closed():
    import requests

    closed = []

    class Reply:
        def raise_for_status(self):
            raise requests.exceptions.HTTPError("500 Server Error")

        def close(self):
            closed.append(True)

    client = RuneApiClient(RuneApiSettings(base_url=lambda: "http://127.0.0.1:9"), post=lambda *_a, **_k: Reply())
    reading = client.read(np.zeros(CROP_SHAPE, np.uint8))
    assert reading.failure is ApiFailure.HTTP_ERROR
    assert closed == [True]
