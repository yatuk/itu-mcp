"""Transient network errors on GET are tried again; POST and the sign-in never are. No network."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

import requests

from ninova_mcp import http_security
from ninova_mcp.client import NinovaClient, NinovaError
from ninova_mcp.moodle_client import MoodleClient, MoodleError


class FakeResponse:
    def __init__(self, status: int = 200, url: str = "https://ninova.itu.edu.tr/Kampus1", text: str = "ok") -> None:
        self.status_code = status
        self.url = url
        self.text = text
        self.headers: dict[str, str] = {}
        self.closed = False

    def close(self) -> None:
        self.closed = True


class Sequence:
    """``send`` that answers or raises from a list, recording each call."""

    def __init__(self, *answers: object) -> None:
        self.answers = list(answers)
        self.calls = 0

    def __call__(self) -> FakeResponse:
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer  # type: ignore[return-value]


class RetryHelperTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch.object(http_security, "_sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def test_connection_error_timeout_and_gateway_errors_are_tried_again(self) -> None:
        dns = requests.ConnectionError("NameResolutionError: obs.itu.edu.tr")
        for first in (dns, requests.ReadTimeout("45 s"), FakeResponse(503), FakeResponse(502), FakeResponse(504)):
            with self.subTest(first=first):
                send = Sequence(first, FakeResponse(200))
                response = http_security.retry_transient_get(send, "GET")
                self.assertEqual((response.status_code, send.calls), (200, 2))
                if isinstance(first, FakeResponse):
                    self.assertTrue(first.closed)

    def test_gives_up_after_two_more_tries_with_backoff(self) -> None:
        send = Sequence(*[requests.ConnectionError("down")] * 3)
        with self.assertRaises(requests.ConnectionError):
            http_security.retry_transient_get(send, "get")
        self.assertEqual(send.calls, 3)
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [1.0, 3.0])
        last = FakeResponse(503)
        send = Sequence(FakeResponse(503), FakeResponse(503), last)
        self.assertIs(http_security.retry_transient_get(send, "GET"), last)

    def test_post_and_other_errors_are_sent_once(self) -> None:
        for method in ("POST", "PUT"):
            send = Sequence(requests.ConnectionError("down"))
            with self.assertRaises(requests.ConnectionError):
                http_security.retry_transient_get(send, method)
            self.assertEqual(send.calls, 1)
            send = Sequence(FakeResponse(503))
            self.assertEqual(http_security.retry_transient_get(send, method).status_code, 503)
        for error in (requests.exceptions.SSLError("bad certificate"), requests.TooManyRedirects("loop")):
            send = Sequence(error)
            with self.assertRaises(type(error)):
                http_security.retry_transient_get(send, "GET")
            self.assertEqual(send.calls, 1)
        send = Sequence(FakeResponse(500))
        self.assertEqual(http_security.retry_transient_get(send, "GET").status_code, 500)
        self.sleep.assert_not_called()


class NinovaClientRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch.object(http_security, "_sleep")
        patcher.start()
        self.addCleanup(patcher.stop)
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        env = patch.dict(os.environ, {"NINOVA_STATE_DIR": state.name, "NINOVA_SESSION_PERSIST": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.client = NinovaClient()

    def test_safe_get_survives_one_dropped_connection(self) -> None:
        answers = [requests.ConnectionError("reset"), FakeResponse()]

        def request(*args, **kwargs):
            answer = answers.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        with patch.object(self.client.session, "request", side_effect=request) as sent:
            response = self.client._safe_request("GET", "https://ninova.itu.edu.tr/Kampus1", timeout=5)
        self.assertEqual((response.status_code, sent.call_count), (200, 2))

    def test_post_and_no_retry_requests_are_sent_once(self) -> None:
        for method, retry in (("POST", True), ("GET", False)):
            with patch.object(self.client.session, "request", side_effect=requests.ConnectionError("down")) as sent:
                with self.assertRaises(NinovaError):
                    self.client._safe_request(method, "https://ninova.itu.edu.tr/Kampus1", retry=retry, timeout=5)
            self.assertEqual(sent.call_count, 1, method)

    def test_login_is_never_repeated_on_a_network_error(self) -> None:
        with patch.object(self.client, "_throttle"), patch.object(
            self.client.session, "request", side_effect=requests.ConnectionError("down"),
        ) as sent:
            with self.assertRaises(NinovaError):
                self.client.login(force=False)
        self.assertEqual(sent.call_count, 1)


class MoodleRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch.object(http_security, "_sleep")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = MoodleClient()
        self.client._min_request_interval = 0

    def test_get_is_tried_again_and_sign_in_is_not(self) -> None:
        url = "https://moodle.itu.edu.tr/my/"
        ok = FakeResponse(url=url)
        with patch.object(self.client.session, "request", side_effect=[requests.ConnectionError("down"), ok]) as sent:
            self.assertIs(self.client._request("GET", url), ok)
        self.assertEqual(sent.call_count, 2)
        with patch.object(self.client.session, "request", side_effect=requests.ConnectionError("down")) as sent:
            with self.assertRaises(MoodleError):
                self.client.login()
        self.assertEqual(sent.call_count, 1)


if __name__ == "__main__":
    unittest.main()
