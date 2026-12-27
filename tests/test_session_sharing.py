"""A session survives a short Ninova hiccup, other processes and several threads.

Every request goes to a recording adapter; nothing reaches the network.
"""

from __future__ import annotations

import json
import threading
import time
import unittest
from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock, patch

import requests

from ninova_mcp import client as client_module
from ninova_mcp.client import NinovaAuthError, NinovaError, SsoRedirectLoopError
from ninova_mcp.http_security import raise_for_status, without_queries
from ninova_mcp.obs_client import ObsClient
from ninova_mcp.session_store import list_to_cookie_jar, save_session
from recording import HTML_OK, RecordingAdapter, offline_app, redirect

NINOVA = "https://ninova.itu.edu.tr"
DASHBOARD = NINOVA + "/Kampus1"
COURSE = NINOVA + "/Sinif/1.2"
MEMBERS = NINOVA + "/members/ogrenci.default.aspx"
NINOVA_LOGIN = NINOVA + "/Login.aspx?ReturnUrl=x&subSessionId=code"
SSO = "https://girisv3.itu.edu.tr/Login.aspx?subSessionId=code"
SSO_HOP = "https://girisv3.itu.edu.tr/Login.aspx?subSessionId=again"
OBS_HOME = "https://obs.itu.edu.tr/ogrenci/"
OBS_JWT = "https://obs.itu.edu.tr/ogrenci/auth/jwt"
LOGIN_PAGE = (200, {"Content-Type": "text/html"}, (
    b'<form method="post"><input name="ctl00$ContentPlaceHolder1$tbUserName" id="ContentPlaceHolder1_tbUserName">'
    b'<input name="ctl00$ContentPlaceHolder1$tbPassword" id="ContentPlaceHolder1_tbPassword"></form>'
))


def cookie(request: requests.PreparedRequest) -> str:
    return str(request.headers.get("Cookie") or "")


class Ninova:
    """A scripted Ninova: which session cookie it accepts is decided by ``accepts``."""

    def __init__(self, test: unittest.TestCase, *, persist: bool = False) -> None:
        self.new_session_works = True
        self.loops = True  # a refused cookie loops; otherwise it gets the login page
        self.good = {"SID=new"}
        self.on_sleep: Callable[[], None] = lambda: None
        self.sleeps: list[float] = []
        self.adapter = RecordingAdapter()
        self.app, _ = offline_app(test, NINOVA_SESSION_PERSIST="1" if persist else "0")
        self.client = self.app.client
        entry = requests.Request("GET", self.client._entry_login_url()).prepare().url
        self.adapter.script = {
            DASHBOARD: self.page, COURSE: self.page, entry: redirect(SSO), SSO: self.sign_on,
            NINOVA_LOGIN: self.ninova_login, MEMBERS: self.members, SSO_HOP: redirect(NINOVA_LOGIN),
        }
        test.enterContext(patch.object(self.client, "_build_session", side_effect=self.build))
        test.enterContext(patch.object(client_module, "_sleep", side_effect=self.sleep))
        self.use("old")

    def build(self) -> requests.Session:
        session = requests.Session()
        session.cookies = client_module._SharedCookieJar()
        session.mount("https://", self.adapter)
        return session

    def use(self, value: str) -> None:
        self.client.session = self.build()
        self.client.session.cookies.set("SID", value, domain="ninova.itu.edu.tr", path="/")

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.on_sleep()

    def accepted(self, request: requests.PreparedRequest) -> bool:
        return cookie(request) in self.good

    def page(self, request: requests.PreparedRequest) -> Any:
        if self.accepted(request):
            return HTML_OK
        return redirect(NINOVA_LOGIN if self.loops else SSO)

    def members(self, request: requests.PreparedRequest) -> Any:
        return HTML_OK if self.accepted(request) else redirect(NINOVA_LOGIN)

    def ninova_login(self, request: requests.PreparedRequest) -> Any:
        # First visit after the sign-on: on to the members page. Then back to the sign-on.
        visits = [item for item in self.adapter.requests[-4:] if str(item.url) == MEMBERS]
        return redirect(SSO_HOP) if visits else redirect(MEMBERS)

    def sign_on(self, request: requests.PreparedRequest) -> Any:
        if request.method != "POST":
            return LOGIN_PAGE
        self.adapter_cookie()
        return redirect(NINOVA_LOGIN)

    def adapter_cookie(self) -> None:
        self.client._active_session().cookies.set("SID", "new", domain="ninova.itu.edu.tr", path="/")

    @property
    def password_posts(self) -> int:
        return sum(1 for item in list(self.adapter.requests) if item.method == "POST")

    def current(self) -> list[str | None]:
        return [item.value for item in self.client.session.cookies]

    def store(self, value: str, saved_at: float | None = None) -> None:
        jar = list_to_cookie_jar([{"name": "SID", "value": value, "domain": "ninova.itu.edu.tr", "path": "/"}])
        save_session(
            self.client.session_path, username="dummy", base_url=NINOVA, jar=jar, login_method="requests",
        )
        if saved_at is not None:
            document = self.stored()
            document["saved_at"] = saved_at
            self.client.session_path.write_text(json.dumps(document), encoding="utf-8")

    def stored(self) -> dict[str, Any]:
        return json.loads(self.client.session_path.read_text(encoding="utf-8"))

    def stored_value(self) -> str:
        return self.stored()["cookies"][0]["value"]


def in_threads(count: int, call: Callable[[], Any]) -> list[Any]:
    """Run ``call`` in ``count`` threads that start together; results or exceptions."""
    barrier = threading.Barrier(count)
    results: list[Any] = []

    def run() -> None:
        barrier.wait()
        try:
            results.append(call())
        except Exception as exc:
            results.append(exc)

    threads = [threading.Thread(target=run) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    return results


class LoginLoopTests(unittest.TestCase):
    """The sign-on accepts the password, but Ninova's members page refuses the new cookie at first."""

    CHAIN = ("girisv3.itu.edu.tr/Login.aspx > ninova.itu.edu.tr/Login.aspx > "
             "ninova.itu.edu.tr/members/ogrenci.default.aspx > ninova.itu.edu.tr/Login.aspx > "
             "girisv3.itu.edu.tr/Login.aspx > ninova.itu.edu.tr/Login.aspx")

    def test_the_cookies_work_a_moment_later_without_a_second_password(self) -> None:
        site = Ninova(self)
        site.good = set()

        def settle() -> None:
            if len(site.sleeps) == 2:
                site.good = {"SID=new"}

        site.on_sleep = settle
        with self.assertLogs("ninova_mcp.client", level="WARNING") as logs:
            result = site.app.refresh_session(force=True)
        self.assertIn(self.CHAIN, logs.output[0])
        self.assertEqual((result["authenticated"], result["renewed"]), (True, True))
        self.assertEqual(site.password_posts, 1)
        self.assertEqual(site.sleeps, [1.5, 4.0])
        self.assertEqual(site.current(), ["new"])

    def test_a_loop_that_stays_keeps_the_old_session_and_the_file(self) -> None:
        site = Ninova(self, persist=True)
        site.good = {"SID=old"}
        site.store("old")
        before = site.client.session_path.read_bytes()
        old = (site.client.session, site.client.last_login_at, site.client.login_method)

        result = site.app.refresh_session(force=True)

        self.assertEqual({key: result[key] for key in result if key != "message"}, {
            "authenticated": False, "error_code": "sso_redirect_loop",
            "retry_after_seconds": 30, "old_session_still_valid": True,
        })
        self.assertNotIn("subSessionId", result["message"])
        self.assertNotIn("?", result["message"])
        self.assertEqual(site.password_posts, 1)
        self.assertEqual((site.client.session, site.client.last_login_at, site.client.login_method), old)
        self.assertEqual(site.current(), ["old"])
        self.assertEqual(site.client.session_path.read_bytes(), before)
        site.client.get(COURSE)
        self.assertEqual(site.password_posts, 1)

    def test_no_old_cookie_reaches_the_new_session(self) -> None:
        site = Ninova(self)
        site.client.session.cookies.set("Extra", "stale", domain="ninova.itu.edu.tr", path="/")
        site.client.login(force=True)
        self.assertEqual(site.current(), ["new"])


class RefreshSessionTests(unittest.TestCase):
    def test_a_working_session_is_not_renewed(self) -> None:
        site = Ninova(self)
        site.good = {"SID=old"}
        result = site.app.refresh_session()
        self.assertEqual((result["authenticated"], result["renewed"]), (True, False))
        self.assertEqual(site.adapter.urls, [DASHBOARD])

    def test_the_obs_token_is_tested_when_obs_is_in_use(self) -> None:
        site = Ninova(self)
        site.good = {"SID=old", "SID=new"}
        token = (200, {"Content-Type": "text/plain"}, b"aa.bb.cc")
        site.adapter.script[OBS_JWT] = token
        site.app.obs._jwt = "stale.to.ken"
        self.assertFalse(site.app.refresh_session()["renewed"])
        self.assertEqual(site.app.obs._jwt, "aa.bb.cc")
        self.assertEqual(site.password_posts, 0)

        site.adapter.script[OBS_JWT] = (401, {}, b"")
        self.assertTrue(site.app.refresh_session()["renewed"])
        self.assertEqual(site.password_posts, 1)
        self.assertIsNone(site.app.obs._jwt)

    def test_a_dead_session_is_renewed(self) -> None:
        site = Ninova(self)
        site.loops = False
        self.assertTrue(site.app.refresh_session()["renewed"])
        self.assertEqual(site.password_posts, 1)

    def test_failures_are_results(self) -> None:
        for error, code in (
            (NinovaAuthError("wrong"), "login_failed"),
            (requests.ConnectionError("Max retries exceeded with url: /Login.aspx?subSessionId=code"), "network_error"),
        ):
            with self.subTest(code=code):
                site = Ninova(self)
                if isinstance(error, NinovaError):
                    self.enterContext(patch.object(site.client, "login", side_effect=error))
                else:
                    def down(_: Any, error: Exception = error) -> Any:
                        raise error

                    site.adapter.script = {url: down for url in site.adapter.script}
                result = site.app.refresh_session(force=True)
                self.assertEqual((result["authenticated"], result["error_code"]), (False, code))
                self.assertIsNone(result["retry_after_seconds"])
                self.assertFalse(result["old_session_still_valid"])
                self.assertNotIn("subSessionId", result["message"])


class GetLoopTests(unittest.TestCase):
    def test_a_loop_that_settles_costs_no_password(self) -> None:
        site = Ninova(self)
        site.on_sleep = lambda: site.good.add("SID=old")
        self.assertEqual(site.client.get(COURSE).url, COURSE)
        self.assertEqual((site.password_posts, site.sleeps), (0, [1.5]))
        self.assertEqual(site.current(), ["old"])

    def test_the_cooldown_allows_one_settle_and_no_password(self) -> None:
        site = Ninova(self)
        site.client._redirect_recovery_blocked_until = time.monotonic() + 200
        with self.assertRaisesRegex(SsoRedirectLoopError, r"refresh_session\(force=true\)") as caught:
            site.client.get(COURSE)
        self.assertGreater(caught.exception.retry_after_seconds, 100)
        self.assertNotIn("subSessionId", str(caught.exception))
        self.assertEqual((site.password_posts, site.sleeps), (0, [1.5]))


class SharedFileTests(unittest.TestCase):
    def test_a_newer_file_is_used_instead_of_the_password(self) -> None:
        for loops in (False, True):
            with self.subTest(loops=loops):
                site = Ninova(self, persist=True)
                site.loops = loops
                site.good = {"SID=other"}
                site.client._session_saved_at = time.time() - 60
                site.store("other")
                site.client.get(COURSE)
                self.assertEqual((site.password_posts, site.current()), (0, ["other"]))

    def test_a_newer_file_that_does_not_work_leads_to_one_sign_in(self) -> None:
        site = Ninova(self, persist=True)
        site.loops = False
        site.client._session_saved_at = time.time() - 60
        site.store("dead")
        site.adapter.script[NINOVA_LOGIN] = redirect(DASHBOARD)
        site.client.get(COURSE)
        self.assertEqual((site.password_posts, site.current(), site.stored_value()), (1, ["new"], "new"))

    def test_an_older_process_does_not_overwrite_a_newer_file(self) -> None:
        site = Ninova(self, persist=True)
        site.good = {"SID=old", "SID=changed"}
        site.client._session_saved_at = time.time() - 3600
        site.store("other")
        site.client.get(COURSE)
        site.use("changed")
        site.client.get(COURSE)
        site.client.get(COURSE)
        self.assertEqual(site.stored_value(), "other")
        # A sign-in of our own is the newest session there is.
        site.good = {"SID=new"}
        site.client.login(force=True)
        self.assertEqual(site.stored_value(), "new")

    def test_the_file_is_written_only_for_new_cookies_or_after_ten_minutes(self) -> None:
        site = Ninova(self, persist=True)
        site.good = {"SID=old", "SID=changed"}
        with patch.object(client_module, "save_session", side_effect=save_session) as save:
            for _ in range(4):
                site.client.get(COURSE)
            self.assertEqual(save.call_count, 1)
            site.use("changed")
            site.client.get(COURSE)
            self.assertEqual((save.call_count, site.stored_value()), (2, "changed"))
            earlier = time.time() - 700
            site.store("changed", saved_at=earlier)
            site.client._session_saved_at = earlier
            site.client.get(COURSE)
            site.client.get(COURSE)
            self.assertEqual(save.call_count, 3)

    def test_a_file_that_cannot_be_written_does_not_fail_the_call(self) -> None:
        site = Ninova(self, persist=True)
        with patch.object(client_module, "save_session", side_effect=PermissionError("open")):
            site.client.login(force=True)
        self.assertEqual(site.current(), ["new"])


class ThreadTests(unittest.TestCase):
    def test_six_threads_on_a_dead_session_send_one_password(self) -> None:
        for loops in (False, True):
            with self.subTest(loops=loops):
                site = Ninova(self)
                site.loops = loops
                site.adapter.script[NINOVA_LOGIN] = (
                    lambda request, site=site: redirect(DASHBOARD if site.accepted(request) else SSO_HOP)
                )
                results = in_threads(6, lambda: site.client.get(COURSE).url)
                self.assertEqual(results, [COURSE] * 6)
                self.assertEqual(site.password_posts, 1)

    def test_six_threads_share_a_failed_first_sign_in(self) -> None:
        site = Ninova(self)
        site.loops = False
        site.client.last_login_at = None
        site.client.session.cookies.clear()
        ready = threading.Barrier(6)
        marks = site.client.session_mark

        def mark() -> tuple[int, int]:
            value = marks()
            if threading.current_thread() not in seen:
                seen.add(threading.current_thread())
                ready.wait(10)
            return value

        def refuse(request: requests.PreparedRequest) -> Any:
            return LOGIN_PAGE

        seen: set[threading.Thread] = set()
        site.adapter.script[SSO] = refuse
        with patch.object(site.client, "session_mark", mark):
            results = in_threads(6, lambda: site.client.get(COURSE))
        self.assertTrue(all(isinstance(item, NinovaAuthError) for item in results), results)
        self.assertEqual(site.password_posts, 1)

    def test_the_interval_holds_between_threads(self) -> None:
        site = Ninova(self)
        site.client._min_request_interval = 0.5
        site.client._last_request_at = 0.0
        waits: list[float] = []
        # Only this module's view of the clock is replaced: the threads need the real one.
        fake = MagicMock(monotonic=lambda: 100.0, sleep=waits.append)
        with patch.object(client_module, "time", fake):
            in_threads(6, site.client._throttle)
        self.assertEqual(sorted(waits), [0.5, 1.0, 1.5, 2.0, 2.5])

    def test_one_threads_recovery_does_not_change_another(self) -> None:
        site = Ninova(self)
        with site.client.without_sign_in():
            self.assertTrue(site.client._recovering_redirect_loop)
            self.assertEqual(in_threads(1, lambda: site.client._recovering_redirect_loop), [False])

    def test_one_token_is_fetched_for_six_threads(self) -> None:
        site = Ninova(self)
        obs = site.app.obs
        fetched = threading.Event()

        def token(_: Any) -> Any:
            fetched.wait(0.2)
            return (200, {"Content-Type": "text/plain"}, b"aa.bb.cc")

        site.adapter.script[OBS_JWT] = token
        self.assertEqual(in_threads(6, obs._get_jwt), ["aa.bb.cc"] * 6)
        self.assertEqual(site.adapter.urls.count(OBS_JWT), 1)

    def test_six_rejected_requests_renew_the_token_once(self) -> None:
        site = Ninova(self)
        site.good = {"SID=old"}
        obs: ObsClient = site.app.obs
        obs._store_jwt("old.to.ken", time.time())
        api = "https://obs.itu.edu.tr/api/x"
        together = threading.Barrier(6)

        def answer(request: requests.PreparedRequest) -> Any:
            if "old.to.ken" in request.headers["Authorization"]:
                together.wait(10)
                return (401, {}, b"")
            return (200, {"Content-Type": "application/json"}, b'{"ok": 1}')

        site.adapter.script[api] = answer
        site.adapter.script[OBS_JWT] = (200, {"Content-Type": "text/plain"}, b"new.to.ken")
        self.assertEqual(in_threads(6, lambda: obs.api_get("/api/x")), [{"ok": 1}] * 6)
        self.assertEqual((site.adapter.urls.count(OBS_JWT), site.password_posts), (1, 0))

    def test_obs_uses_a_newer_file_before_the_password(self) -> None:
        site = Ninova(self, persist=True)
        site.good = {"SID=old", "SID=other"}
        site.client._session_saved_at = time.time() - 60
        site.store("other")
        site.adapter.script[OBS_JWT] = lambda request: (
            (200, {"Content-Type": "text/plain"}, b"aa.bb.cc") if site.current() == ["other"] else (401, {}, b"")
        )
        self.assertEqual(site.app.obs._get_jwt(), "aa.bb.cc")
        self.assertEqual(site.password_posts, 0)


class MessageTests(unittest.TestCase):
    def test_queries_are_removed(self) -> None:
        self.assertEqual(
            without_queries("pool(host='a'): url: /Login.aspx?subSessionId=code&x=1 (Caused by 'b')"),
            "pool(host='a'): url: /Login.aspx (Caused by 'b')",
        )
        response = requests.Response()
        response.status_code, response.reason, response.url = 404, "Not Found", COURSE + "?subSessionId=code"
        with self.assertRaises(requests.HTTPError) as caught:
            raise_for_status(response)
        self.assertEqual(str(caught.exception), f"404 Client Error: Not Found for url: {COURSE}")
        self.assertIs(caught.exception.response, response)


if __name__ == "__main__":
    unittest.main()
