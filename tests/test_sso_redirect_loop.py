"""Stale cookies can make Ninova and the İTÜ sign-on redirect to each other forever.

Neither side shows the login form, so the login-page check never fires and the
long-lived session keeps looping on every request. The client drops its cookies,
logs in from scratch once and repeats the GET. Every request goes to a
recording adapter; nothing reaches the network.
"""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import patch

import requests

from ninova_mcp.client import NinovaError
from recording import HTML_OK, RecordingAdapter, offline_app, redirect

NINOVA = "https://ninova.itu.edu.tr"
DASHBOARD = NINOVA + "/Kampus1"
COURSE = NINOVA + "/Sinif/1.2"
LOOP_NINOVA = NINOVA + "/Login.aspx?ReturnUrl=%2FKampus1"
LOOP_SSO = "https://girisv3.itu.edu.tr/Login.aspx?subSessionId=loop"
SSO = "https://girisv3.itu.edu.tr/Login.aspx?ReturnUrl=ninova"

LOGIN_FORM = (
    b'<html><body><form method="post" action="./Login.aspx">'
    b'<input type="hidden" name="__VIEWSTATE" value="vs">'
    b'<input name="ctl00$ContentPlaceHolder1$tbUserName" id="ContentPlaceHolder1_tbUserName">'
    b'<input name="ctl00$ContentPlaceHolder1$tbPassword" id="ContentPlaceHolder1_tbPassword">'
    b"</form></body></html>"
)
LOGIN_PAGE = (200, {"Content-Type": "text/html"}, LOGIN_FORM)


def sent_url(url: str) -> str:
    """The URL as requests puts it on the wire (it upper-cases %2f)."""
    return str(requests.Request("GET", url).prepare().url)


class SsoRedirectLoopTests(unittest.TestCase):
    def client(self, *, course_keeps_looping: bool = False, entry_loops: bool = False) -> tuple[Any, RecordingAdapter]:
        state = {"fresh_login": False}

        def after_fresh_login(_: requests.PreparedRequest) -> Any:
            return HTML_OK if state["fresh_login"] else redirect(LOOP_NINOVA)

        def sign_on(request: requests.PreparedRequest) -> Any:
            if request.method == "POST":
                state["fresh_login"] = True
                return redirect(DASHBOARD)
            return LOGIN_PAGE

        app, adapter = offline_app(self, {
            DASHBOARD: after_fresh_login,
            COURSE: redirect(LOOP_NINOVA) if course_keeps_looping else after_fresh_login,
            LOOP_NINOVA: redirect(LOOP_SSO),
            LOOP_SSO: redirect(LOOP_NINOVA),
            SSO: sign_on,
        })
        client = app.client
        entry = sent_url(client._entry_login_url())
        adapter.script[entry] = redirect(LOOP_SSO if entry_loops else SSO)

        def build() -> requests.Session:
            session = requests.Session()
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            return session

        self.enterContext(patch.object(client, "_build_session", side_effect=build))
        self.enterContext(patch("ninova_mcp.client._sleep"))
        return client, adapter

    @staticmethod
    def password_posts(adapter: RecordingAdapter) -> list[str]:
        return [
            str(item.url) for item in adapter.requests
            if item.method == "POST" and item.body
            and "dummy-password" in (item.body if isinstance(item.body, str) else item.body.decode())
        ]

    def test_loop_drops_the_cookies_logs_in_once_and_repeats_the_get(self) -> None:
        client, adapter = self.client()
        old_session = client.session
        old_session.cookies.set("ITUGirisV3", "stale", domain="ninova.itu.edu.tr")

        html, response = client.get_html("/Kampus1")

        self.assertEqual(response.url, DASHBOARD)
        self.assertIn("ok", html.lower())
        self.assertEqual(self.password_posts(adapter), [SSO])
        self.assertIsNot(client.session, old_session)
        self.assertNotIn("stale", [cookie.value for cookie in client.session.cookies])
        self.assertFalse(client._recovering_redirect_loop)

    def test_course_page_recovers_the_same_way(self) -> None:
        client, adapter = self.client()

        html, response = client.get_html("/Sinif/1.2")

        self.assertEqual(response.url, COURSE)
        self.assertIn("ok", html.lower())
        self.assertEqual(self.password_posts(adapter), [SSO])

    def test_loop_that_survives_the_fresh_login_fails_without_a_second_login(self) -> None:
        client, adapter = self.client(course_keeps_looping=True)

        with self.assertRaisesRegex(NinovaError, "even after a fresh login"):
            client.get_html("/Sinif/1.2")

        self.assertEqual(self.password_posts(adapter), [SSO])
        self.assertFalse(client._recovering_redirect_loop)

    def test_loop_inside_the_fresh_login_does_not_recurse(self) -> None:
        client, adapter = self.client(entry_loops=True)

        with self.assertRaises(NinovaError):
            client.get_html("/Kampus1")

        entry = sent_url(client._entry_login_url())
        self.assertEqual(sum(1 for url in adapter.urls if url == entry), 1)
        self.assertEqual(self.password_posts(adapter), [])
        self.assertFalse(client._recovering_redirect_loop)

    def test_a_post_that_loops_is_not_repeated_and_triggers_no_login(self) -> None:
        client, adapter = self.client()

        with self.assertRaises(NinovaError):
            client._safe_request("POST", LOOP_NINOVA, data={"x": "1"}, timeout=5)

        self.assertEqual([item.method for item in adapter.requests][0], "POST")
        self.assertEqual(sum(1 for item in adapter.requests if item.method == "POST"), 1)
        self.assertEqual(self.password_posts(adapter), [])

    def test_loop_is_caught_on_the_third_visit_and_logged_without_queries(self) -> None:
        client, adapter = self.client(course_keeps_looping=True)

        with self.assertLogs("ninova_mcp.client", level="WARNING") as logs, self.assertRaises(NinovaError):
            client.get_html("/Sinif/1.2")

        # The first try, two looks at the dashboard with the same cookies and the
        # try after the fresh login. Without the repeat limit each walks ten hops.
        self.assertEqual([line.count(" > ") for line in logs.output], [5, 5, 5, 5])
        self.assertIn("ninova.itu.edu.tr/Login.aspx > girisv3.itu.edu.tr/Login.aspx", logs.output[0])
        self.assertNotIn("subSessionId", "".join(logs.output))
        self.assertNotIn("ReturnUrl", "".join(logs.output))

    def test_a_loop_that_keeps_going_sends_the_password_once_per_cooldown(self) -> None:
        from ninova_mcp import client as client_module

        client, adapter = self.client(course_keeps_looping=True)
        clock = [1000.0]
        self.enterContext(patch.object(client_module.time, "monotonic", side_effect=lambda: clock[0]))

        for _ in range(5):
            with self.assertRaises(NinovaError):
                client.get_html("/Sinif/1.2")
        self.assertEqual(len(self.password_posts(adapter)), 1)
        with self.assertRaisesRegex(NinovaError, "refresh_session"):
            client.get_html("/Sinif/1.2")

        clock[0] += client_module.REDIRECT_RECOVERY_COOLDOWN_SECONDS + 1
        with self.assertRaises(NinovaError):
            client.get_html("/Sinif/1.2")
        self.assertEqual(len(self.password_posts(adapter)), 2)

    def test_refresh_session_still_signs_in_during_the_cooldown(self) -> None:
        client, adapter = self.client(course_keeps_looping=True)
        with self.assertRaises(NinovaError):
            client.get_html("/Sinif/1.2")
        client.login(force=True)
        self.assertEqual(len(self.password_posts(adapter)), 2)

class RepeatLimitTests(unittest.TestCase):
    """A normal sign-in passes a page twice; only a third visit is a loop."""

    @staticmethod
    def follow(chain: list[str], limit: int | None):
        from ninova_mcp.http_security import request_with_safe_redirects

        class Response(requests.Response):
            def close(self) -> None:
                pass

        class Session:
            def request(self, method, url, **kwargs):
                response = Response()
                response.url = url
                index = int(url.rsplit("=", 1)[1])
                if index + 1 < len(chain):
                    response.status_code = 302
                    response.headers["Location"] = f"{chain[index + 1]}?step={index + 1}"
                else:
                    response.status_code = 200
                return response

        return request_with_safe_redirects(
            Session(), "GET", f"{chain[0]}?step=0", validate_url=lambda url: None, repeat_limit=limit,
        )

    def test_two_visits_pass_and_a_fresh_query_does_not_hide_a_loop(self) -> None:
        from ninova_mcp.http_security import RedirectChainError

        login, sign_on = NINOVA + "/Login.aspx", "https://girisv3.itu.edu.tr/Login.aspx"
        self.assertEqual(self.follow([login, sign_on, sign_on, login, DASHBOARD], 3).status_code, 200)
        with self.assertRaises(RedirectChainError) as caught:
            self.follow([login, sign_on] * 4 + [DASHBOARD], 3)
        self.assertEqual(caught.exception.chain[-1], "ninova.itu.edu.tr/Login.aspx")
        self.assertEqual(len(caught.exception.chain), 5)
        self.assertEqual(self.follow([login, sign_on] * 4 + [DASHBOARD], None).status_code, 200)

if __name__ == "__main__":
    unittest.main()
