"""A tool's own time limit caps every request made inside it."""

from __future__ import annotations

import contextvars
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import requests

from ninova_mcp import time_budget
from ninova_mcp.http_security import request_with_safe_redirects, retry_transient_get


class TimeBudgetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 100.0
        self.enterContext(patch.object(time_budget, "_clock", side_effect=lambda: self.now))

    def test_without_a_limit_nothing_changes(self) -> None:
        self.assertIsNone(time_budget.remaining())
        self.assertEqual(time_budget.capped_timeout(30), 30)

    def test_the_shorter_limit_wins_and_ends_with_its_block(self) -> None:
        with time_budget.time_budget(10):
            with time_budget.time_budget(60):
                self.assertEqual(time_budget.remaining(), 10)
            self.now += 4
            self.assertEqual(time_budget.capped_timeout(30), 6)
        self.assertIsNone(time_budget.remaining())

    def test_requests_are_capped_and_then_refused(self) -> None:
        sent = []

        class Session:
            def request(self, method, url, **kwargs):
                sent.append(kwargs["timeout"])
                response = requests.Response()
                response.status_code, response.url = 200, url
                return response

        def get():
            return request_with_safe_redirects(Session(), "GET", "https://example.org/", validate_url=lambda url: None, timeout=30)

        with time_budget.time_budget(8):
            get()
            self.now += 9
            with self.assertRaises(time_budget.TimeBudgetExceeded):
                retry_transient_get(get, "GET")
        self.assertEqual(sent, [8])

    def test_a_worker_thread_gets_the_limit_through_its_context(self) -> None:
        with time_budget.time_budget(5), ThreadPoolExecutor(1) as pool:
            context = contextvars.copy_context()
            self.assertEqual(pool.submit(context.run, time_budget.remaining).result(), 5)


if __name__ == "__main__":
    unittest.main()
