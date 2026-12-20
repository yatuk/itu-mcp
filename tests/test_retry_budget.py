"""The GET retry stops when its time budget is spent, and the pool sites retry too. No network."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import requests

from ninova_mcp import http_security, pool_account, pool_client


class Clock:
    """A fake monotonic clock that each ``send`` moves forward."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class FakeResponse:
    def __init__(self, status: int = 200) -> None:
        self.status_code = status
        self.headers: dict[str, str] = {}
        self.text = "ok"
        self.url = "https://fizikhavuz.itu.edu.tr/"

    def close(self) -> None:
        pass


class BudgetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = Clock()
        for name, value in (("_clock", self.clock), ("_sleep", lambda seconds: None)):
            patcher = patch.object(http_security, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_two_slow_timeouts_end_the_retry(self) -> None:
        calls = []

        def send():
            calls.append(1)
            self.clock.now += 45.0  # a full read timeout
            raise requests.ReadTimeout("slow")

        with self.assertRaises(requests.ReadTimeout):
            http_security.retry_transient_get(send, "GET")
        self.assertEqual(len(calls), 2)

    def test_quick_failures_still_get_every_try(self) -> None:
        calls = []

        def send():
            calls.append(1)
            self.clock.now += 0.1
            raise requests.ConnectionError("dns")

        with self.assertRaises(requests.ConnectionError):
            http_security.retry_transient_get(send, "GET")
        self.assertEqual(len(calls), 3)

    def test_a_gateway_answer_after_the_budget_is_returned(self) -> None:
        calls = []

        def send():
            calls.append(1)
            self.clock.now += 59.5
            return FakeResponse(503)

        self.assertEqual(http_security.retry_transient_get(send, "GET").status_code, 503)
        self.assertEqual(len(calls), 1)


class PoolRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch.object(http_security, "_sleep", lambda seconds: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_pool_site_get_is_tried_again(self) -> None:
        answers = [requests.ConnectionError("dns"), FakeResponse()]

        def fake(*args, **kwargs):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with patch.object(pool_client, "request_with_safe_redirects", fake):
            self.assertEqual(pool_client.PoolSiteClient()._get("https://fizikhavuz.itu.edu.tr/").status_code, 200)

    def test_physics_account_post_is_sent_once(self) -> None:
        calls = []

        def fake(session, method, url, **kwargs):
            calls.append(method)
            raise requests.ConnectionError("down")

        with patch.object(pool_account, "request_with_safe_redirects", fake):
            client = pool_account.PhysicsPoolClient.__new__(pool_account.PhysicsPoolClient)
            client.session = requests.Session()
            with self.assertRaises(pool_account.PoolAccountError):
                client._request("POST", "https://fizikhavuz.itu.edu.tr/login")
            with self.assertRaises(pool_account.PoolAccountError):
                client._request("GET", "https://fizikhavuz.itu.edu.tr/")
        self.assertEqual(calls, ["POST", "GET", "GET", "GET"])
