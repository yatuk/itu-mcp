from __future__ import annotations

import copy
import logging
import math
import os
import re
import threading
import time
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import requests
from requests.cookies import RequestsCookieJar

from .credentials import MISSING_CREDENTIALS_MESSAGE, resolve_credentials
from .env import load_ninova_env
from .http_security import (
    RequestTarget,
    raise_for_status,
    request_with_safe_redirects,
    require_https_host,
    retry_transient_get,
    without_queries,
)
from .operator_settings import EXTRA_SSO_HOSTS_ENV, extra_sso_hosts
from .parsing import clean_text, make_soup, normalize_lookup_text, normalize_url
from .sign_in_challenge import Challenge, challenge_message, find_challenge
from .session_store import (
    cookie_fingerprint,
    default_session_path,
    load_session,
    save_session,
    session_persist_enabled,
    stored_saved_at,
)
from .time_budget import remaining

DEFAULT_TIMEOUT = 30
DEFAULT_REQUEST_DELAY_SECONDS = 0.12
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/147.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
}
LOGIN_URL_RE = re.compile(r"girisv3\.itu\.edu\.tr/Login\.aspx", re.IGNORECASE)

# Exact hosts, never a suffix match. Evidence for each one is in the code that
# uses it: NINOVA_HOST is the only value NINOVA_BASE_URL may have, the single
# sign-on form lives on SSO_LOGIN_HOST (LOGIN_URL_RE above), PORTAL_HOST is
# PORTAL_BASE_URL below, OBS_HOST is the only value NINOVA_OBS_BASE_URL may
# have (ObsClient sends its requests through this client's session), and
# HELP_DESK_HOST is HELP_BASE in help_tickets.
NINOVA_HOST = "ninova.itu.edu.tr"
SSO_LOGIN_HOST = "girisv3.itu.edu.tr"
# A sign-in passes each page at most twice: ninova/Login.aspx before and after
# the sign-on, girisv3/Login.aspx before and after its cookie check. A third
# visit is a loop, even though the sign-on puts a new subSessionId in every hop.
REDIRECT_REPEAT_LIMIT = 3
# After the sign-on page asked for a CAPTCHA or a code, no automatic sign-in for
# this long: each one could send the password, and a text message to the user.
CHALLENGE_COOLDOWN_SECONDS = 3600.0
# At most one automatic fresh login per this many seconds, see _safe_request.
REDIRECT_RECOVERY_COOLDOWN_SECONDS = 300.0
# Right after a sign-on Ninova's members page can refuse the new cookie for a
# few seconds and send the browser round in a circle. The same cookies work a
# moment later, so they are tried again after these waits.
SETTLE_DELAYS_SECONDS = (1.5, 4.0)
# What a caller is told to wait when the cookies did not settle in that time.
LOOP_RETRY_AFTER_SECONDS = 30
# An unchanged session is written again this long after its last save, so the
# stored copy does not reach its maximum age while the session is in use.
SESSION_RESAVE_SECONDS = 600.0
_LOG = logging.getLogger(__name__)


def _log_redirect_loop(method: str, exc: Exception) -> None:
    """Record where a loop went, for finding the İTÜ-side trigger. No query strings, no cookies."""
    chain = getattr(exc, "chain", None)
    if chain:
        _LOG.warning("Redirect loop on %s: %s", method.upper(), " > ".join(chain))
SSO_LOGIN_PATH = "/login.aspx"
PORTAL_HOST = "portal.itu.edu.tr"
OBS_HOST = "obs.itu.edu.tr"
HELP_DESK_HOST = "yardim.itu.edu.tr"


def _request_delay_seconds() -> float:
    raw = os.getenv("NINOVA_REQUEST_DELAY_MS")
    if raw is None or not str(raw).strip():
        return DEFAULT_REQUEST_DELAY_SECONDS
    try:
        return max(0.0, float(raw) / 1000.0)
    except ValueError:
        return DEFAULT_REQUEST_DELAY_SECONDS


class NinovaError(RuntimeError):
    """Base Ninova error."""


class NinovaAuthError(NinovaError):
    """Authentication failed."""


class SsoRedirectLoopError(NinovaError):
    """Ninova and the İTÜ sign-on kept redirecting to each other."""

    def __init__(self, message: str, *, retry_after_seconds: int | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class _SharedCookieJar(RequestsCookieJar):
    """Iterates over a snapshot: another thread may store a cookie meanwhile."""

    def __iter__(self) -> Iterator[Any]:
        with self._cookies_lock:
            return iter(list(super().__iter__()))


def _sleep(seconds: float) -> None:
    """Indirection so tests can patch the settle wait away."""
    time.sleep(seconds)


class SignInChallengeError(NinovaAuthError):
    """The sign-on page wants a CAPTCHA or a code from a person."""

    def __init__(self, challenge: Challenge, *, password_sent: bool) -> None:
        super().__init__(challenge_message(challenge, password_sent=password_sent))
        self.challenge = challenge
        self.password_sent = password_sent

    def __reduce__(self) -> tuple[Any, ...]:
        return _challenge_error, (self.challenge, self.password_sent)


def _challenge_error(challenge: Challenge, password_sent: bool) -> SignInChallengeError:
    return SignInChallengeError(challenge, password_sent=password_sent)


@dataclass(slots=True)
class NinovaCredentials:
    username: str
    password: str

    @classmethod
    def from_env(cls) -> "NinovaCredentials":
        load_ninova_env()
        # Environment first, then the OS keychain: see credentials.py.
        resolved = resolve_credentials()
        if not resolved.username or not resolved.password:
            raise NinovaAuthError(MISSING_CREDENTIALS_MESSAGE)
        return cls(username=resolved.username, password=resolved.password)


class NinovaClient:
    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = (base_url or os.getenv("NINOVA_BASE_URL") or "https://ninova.itu.edu.tr").rstrip("/")
        try:
            base_target = require_https_host(self.base_url, {NINOVA_HOST})
        except ValueError as exc:
            raise NinovaError("NINOVA_BASE_URL must be https://ninova.itu.edu.tr") from exc
        # The one host that a URL or path coming from a tool argument may name.
        self.ninova_host = base_target.host
        self.credentials = NinovaCredentials.from_env()
        self.session = self._build_session()
        self.last_login_at: str | None = None
        self.login_method: str | None = None
        # Tools may use this client from several threads. ``_local`` holds what
        # belongs to one thread only: the session it is signing in on, and
        # whether its requests may start a sign-in. The lock admits one sign-in
        # at a time; the two counters tell the threads that waited for it what
        # happened (see session_mark).
        self._local = threading.local()
        self._login_lock = threading.RLock()
        self._session_generation = 0
        self._login_failures = 0
        self._last_login_error: NinovaError | None = None
        self._retired_session: requests.Session | None = None
        # The stored copy: when our session was saved and with which cookies.
        self._persist_lock = threading.Lock()
        self._session_saved_at = 0.0
        self._rejected_saved_at = 0.0
        self._saved_cookies: frozenset[Any] | None = None
        self._session_worked = False
        # Until this monotonic time a redirect loop fails at once instead of
        # starting another fresh login (see _safe_request).
        self._redirect_recovery_blocked_until = 0.0
        self._challenge_until = 0.0
        self._challenge_error: SignInChallengeError | None = None
        self._min_request_interval = _request_delay_seconds()
        self._throttle_lock = threading.Lock()
        self._last_request_at = 0.0
        state_root = os.getenv("NINOVA_STATE_DIR")
        self.session_path = default_session_path(state_root)
        self._try_restore_session()

    def _build_session(self) -> requests.Session:
        session = requests.Session()
        session.cookies = _SharedCookieJar()
        session.headers.update(DEFAULT_HEADERS)
        return session

    def _install_session(self, session: requests.Session) -> None:
        """Make ``session`` the one every thread uses from now on.

        ``requests.Session`` has no ``__del__``, so the old connection pool
        must be closed explicitly. Another thread may still be reading from
        the session replaced just now, so it is closed at the next change.
        """
        if session is not self.session:
            if self._retired_session is not None:
                self._retired_session.close()
            self._retired_session, self.session = self.session, session
        self._session_worked = True
        self._session_generation += 1

    @contextmanager
    def without_sign_in(self) -> Iterator[None]:
        """In this thread, a redirect loop fails instead of starting a sign-in."""
        before = self._recovering_redirect_loop
        self._local.no_sign_in = True
        try:
            yield
        finally:
            self._local.no_sign_in = before

    @property
    def _recovering_redirect_loop(self) -> bool:
        return getattr(self._local, "no_sign_in", False)

    @contextmanager
    def _use_session(self, session: requests.Session) -> Iterator[None]:
        """Send this thread's requests on ``session``, which nobody else sees yet."""
        before = getattr(self._local, "session", None)
        self._local.session = session
        try:
            with self.without_sign_in():
                yield
        finally:
            self._local.session = before

    def _active_session(self) -> requests.Session:
        return getattr(self._local, "session", None) or self.session

    def _load_saved_session(self) -> dict[str, Any] | None:
        return load_session(
            self.session_path,
            username=self.credentials.username,
            base_url=self.base_url,
        )

    def _install_saved_session(self, session: requests.Session, saved: dict[str, Any]) -> None:
        self._install_session(session)
        self._session_saved_at = saved["saved_at"]
        self._saved_cookies = cookie_fingerprint(saved["jar"])
        self._mark_logged_in(saved.get("login_method") or "restored-session")

    def _session_from(self, saved: dict[str, Any]) -> requests.Session:
        session = self._build_session()
        for cookie in saved["jar"]:
            session.cookies.set_cookie(cookie)
        return session

    def _try_restore_session(self) -> bool:
        saved = self._load_saved_session()
        if saved is None:
            return False
        # Soft mark; ensure_logged_in(verify=True) / first get will re-login if dead.
        self._install_saved_session(self._session_from(saved), saved)
        return True

    def _adopt_newer_saved_session(self) -> bool:
        """Switch to a session another process saved after ours, if it works.

        Costs one dashboard request and never sends the password.
        """
        saved = self._load_saved_session()
        if saved is None or saved["saved_at"] <= max(self._session_saved_at, self._rejected_saved_at):
            return False
        if cookie_fingerprint(saved["jar"]) == cookie_fingerprint(self.session.cookies):
            return False
        session = self._session_from(saved)
        with self._use_session(session):
            works = self._dashboard_answers()
        if not works:
            self._rejected_saved_at = saved["saved_at"]
            session.close()
            return False
        self._install_saved_session(session, saved)
        return True

    def _persist_session(self, *, signed_in: bool = False) -> None:
        """Save the session for the next start and for other running processes.

        Without a new sign-in, only a session that works is saved, only when
        its cookies changed or the last save is old, and never over a file
        that another process saved after ours.
        """
        if not session_persist_enabled():
            return
        with self._persist_lock:
            cookies = cookie_fingerprint(self.session.cookies)
            if not signed_in:
                if not self._session_worked:
                    return
                recent = time.time() - self._session_saved_at < SESSION_RESAVE_SECONDS
                if recent and cookies == self._saved_cookies:
                    return
                stored_at = stored_saved_at(self.session_path)
                if stored_at is not None and stored_at > self._session_saved_at:
                    stored = self._load_saved_session()
                    if stored is not None and cookie_fingerprint(stored["jar"]) == cookies:
                        # The same session, saved by another process.
                        self._session_saved_at = stored["saved_at"]
                    self._saved_cookies = cookies
                    return
            try:
                saved_at = save_session(
                    self.session_path,
                    username=self.credentials.username,
                    base_url=self.base_url,
                    jar=self.session.cookies,
                    login_method=self.login_method,
                )
            except OSError as exc:
                # Another process can hold the file open on Windows. The
                # session itself works; the next call saves it.
                _LOG.warning("The session could not be saved: %s", type(exc).__name__)
                self._saved_cookies = None
                return
            self._session_saved_at = saved_at or 0.0
            self._saved_cookies = cookies

    def _throttle(self) -> None:
        """Space out requests so bulk syncs do not hammer Ninova.

        Each caller reserves the next free slot under the lock and waits for
        it outside, so threads keep the interval between each other too.
        """
        if self._min_request_interval <= 0:
            return
        with self._throttle_lock:
            now = time.monotonic()
            slot = max(now, self._last_request_at + self._min_request_interval)
            self._last_request_at = slot
        if slot > now:
            time.sleep(slot - now)

    def _dashboard_url(self) -> str:
        return f"{self.base_url}/Kampus1"

    def _entry_login_url(self) -> str:
        return f"{self.base_url}/Login.aspx?ReturnUrl=%2fmembers%2fogrenci.default.aspx"

    def _decode_response(self, response: requests.Response) -> str:
        if not response.encoding or response.encoding.lower() == "iso-8859-1":
            response.encoding = response.apparent_encoding or response.encoding
        return response.text

    def _looks_like_login_page(self, response: requests.Response, html: str | None = None) -> bool:
        parsed = urlparse(response.url)
        if LOGIN_URL_RE.search(response.url):
            return True
        if parsed.path.lower().endswith("/login.aspx") and parsed.netloc.startswith("girisv3."):
            return True
        text = html if html is not None else self._decode_response(response)
        return (
            "ContentPlaceHolder1_tbUserName" in text
            and "ContentPlaceHolder1_tbPassword" in text
        )

    def _extract_login_error(self, html: str) -> str | None:
        soup = make_soup(html)
        selectors = [
            ".validation-summary-errors",
            ".error",
            "#ContentPlaceHolder1_lblMessage",
        ]
        for selector in selectors:
            node = soup.select_one(selector)
            if node:
                text = clean_text(node.get_text(" ", strip=True))
                if text:
                    return text
        text = clean_text(soup.get_text(" ", strip=True))
        normalized_text = normalize_lookup_text(text)
        for marker in (
            "hatali",
            "hatali kullanici",
            "yanlis",
            "invalid",
            "unsuccessful",
            "failed",
        ):
            if marker in normalized_text:
                return text[:300]
        return None

    def _stop_at_challenge(self, html: str, *, password_sent: bool) -> None:
        challenge = find_challenge(html)
        if challenge is None:
            return
        self._challenge_until = time.monotonic() + CHALLENGE_COOLDOWN_SECONDS
        raise SignInChallengeError(challenge, password_sent=password_sent)

    def forget_challenge(self) -> None:
        """Let the next sign-in try again; for a sign-in the user asked for."""
        self._challenge_until = 0.0
        self._challenge_error = None

    def _build_login_payload(self, login_html: str) -> dict[str, str]:
        soup = make_soup(login_html)
        payload: dict[str, str] = {}
        for input_tag in soup.select("input[name]"):
            input_name = input_tag.get("name")
            if not input_name:
                continue
            payload[input_name] = input_tag.get("value", "")

        payload["ctl00$ContentPlaceHolder1$tbUserName"] = self.credentials.username
        payload["ctl00$ContentPlaceHolder1$tbPassword"] = self.credentials.password
        payload["ctl00$ContentPlaceHolder1$btnLogin"] = payload.get(
            "ctl00$ContentPlaceHolder1$btnLogin", "Login"
        )
        return payload

    def _mark_logged_in(self, method: str) -> None:
        self.last_login_at = datetime.now(tz=UTC).isoformat()
        self.login_method = method

    def login(self, force: bool = False) -> dict[str, Any]:
        """Sign in. ``force`` starts from an empty session and always asks İTÜ.

        A forced sign-in runs on a session of its own, which replaces the
        current one only once it works. Until then, and after a failure, the
        current session and the saved file stay as they are.
        """
        with self._login_lock:
            if not force and self.last_login_at is not None and self.is_authenticated():
                self._persist_session()
                return self.session_info()
            session = self._build_session() if force else self.session
            try:
                if not force:
                    return self._sign_in()
                with self._use_session(session):
                    return self._sign_in()
            except NinovaError as exc:
                self._login_failures += 1
                self._last_login_error = exc
                raise
            finally:
                if force and session is not self.session:
                    session.close()

    def session_mark(self) -> tuple[int, int]:
        """Take this before a request and pass it to ``renew_session`` if that request met the login page."""
        return self._session_generation, self._login_failures

    def use_newer_session(self, mark: tuple[int, int]) -> bool:
        """True when a session newer than ``mark`` is in use now. Never sends the password.

        It comes from another thread that signed in meanwhile, or from the
        file another process saved.
        """
        with self._login_lock:
            return self._session_generation != mark[0] or self._adopt_newer_saved_session()

    def renew_session(self, mark: tuple[int, int]) -> dict[str, Any]:
        """Replace a session that died; of several threads only the first signs in."""
        with self._login_lock:
            if self.use_newer_session(mark):
                return self.session_info()
            self._raise_shared_failure(mark)
            return self.login(force=True)

    def _raise_shared_failure(self, mark: tuple[int, int]) -> None:
        """Fail like the sign-in that failed since ``mark``, instead of sending the password again."""
        if self._login_failures != mark[1] and self._last_login_error is not None:
            raise copy.copy(self._last_login_error) from self._last_login_error

    def _dashboard_answers(self) -> bool:
        """One look at the dashboard with the cookies at hand, without any recovery."""
        self._throttle()
        try:
            with self.without_sign_in():
                response = self._safe_request(
                    "GET", self._dashboard_url(), allowed_hosts=self._ninova_flow_hosts(),
                    timeout=DEFAULT_TIMEOUT, retry=False,
                )
        except NinovaError:
            return False
        return response.status_code < 400 and not self._looks_like_login_page(response)

    def _settle(self, tries: int = len(SETTLE_DELAYS_SECONDS)) -> bool:
        """After a loop, wait briefly and see whether Ninova accepts the same cookies."""
        for delay in SETTLE_DELAYS_SECONDS[:tries]:
            left = remaining()
            if left is not None and left <= delay:
                return False
            _sleep(delay)
            if self._dashboard_answers():
                return True
        return False

    def session_works(self, *, settle: bool = False) -> bool:
        """Whether the current session opens the dashboard. Never signs in."""
        if self.last_login_at is None:
            return False
        return self._dashboard_answers() or (settle and self._settle(1))

    def _finish_sign_in(self, method: str) -> dict[str, Any]:
        self._install_session(self._active_session())
        self._mark_logged_in(method)
        self._persist_session(signed_in=True)
        return self.session_info()

    def _finish_after_loop(self, loop: SsoRedirectLoopError) -> dict[str, Any]:
        """The password was accepted but Ninova looped: wait for the cookies, do not send it again."""
        if self._settle():
            return self._finish_sign_in("requests")
        raise SsoRedirectLoopError(
            "The İTÜ sign-on accepted the login, but Ninova keeps redirecting back to it. "
            f"This usually passes in under a minute; try again in {LOOP_RETRY_AFTER_SECONDS} s. ({loop})",
            retry_after_seconds=LOOP_RETRY_AFTER_SECONDS,
        ) from loop

    def _sign_in(self) -> dict[str, Any]:
        if self._challenge_error is not None and time.monotonic() < self._challenge_until:
            raise copy.copy(self._challenge_error)
        try:
            return self._submit_sign_in()
        except SignInChallengeError as exc:
            self._challenge_error = exc
            raise

    def _submit_sign_in(self) -> dict[str, Any]:
        ninova_flow = self._ninova_flow_hosts()
        self._throttle()
        response = self._safe_request(
            "GET", self._entry_login_url(), allowed_hosts=ninova_flow, timeout=DEFAULT_TIMEOUT,
            retry=False,
        )
        html = self._decode_response(response)
        if not self._looks_like_login_page(response, html=html):
            self._throttle()
            dashboard = self._safe_request(
                "GET", self._dashboard_url(), allowed_hosts=ninova_flow, timeout=DEFAULT_TIMEOUT,
                retry=False,
            )
            dashboard_html = self._decode_response(dashboard)
            if self._looks_like_login_page(dashboard, html=dashboard_html):
                raise NinovaAuthError(
                    "Unexpected login flow while opening Ninova dashboard. "
                    "The ITU login page markup may have changed."
                )
            return self._finish_sign_in("existing-session")

        self._stop_at_challenge(html, password_sent=False)
        payload = self._build_login_payload(html)
        if "ctl00$ContentPlaceHolder1$tbUserName" not in payload and "ContentPlaceHolder1_tbUserName" not in html:
            raise NinovaAuthError(
                "Could not find Ninova login form fields on the page. "
                "ITU may have changed the login markup; try enabling Playwright "
                "fallback (do not set NINOVA_DISABLE_PLAYWRIGHT_FALLBACK=1)."
            )
        # The payload carries the password. It goes to the sign-on host only:
        # a page that merely looks like the login form on any other host gets
        # nothing, and a redirect cannot replay the form elsewhere.
        login_url = self._require_sso_login_url(response.url)
        self._throttle()
        try:
            login_response = self._safe_request(
                "POST",
                login_url,
                data=payload,
                headers={"Referer": login_url},
                allowed_hosts=ninova_flow,
                body_hosts={SSO_LOGIN_HOST},
                timeout=DEFAULT_TIMEOUT,
                retry=False,
            )
        except SsoRedirectLoopError as exc:
            return self._finish_after_loop(exc)
        login_html = self._decode_response(login_response)
        if urlparse(login_response.url).hostname == SSO_LOGIN_HOST:
            # Still on the sign-on host, perhaps on a page of its own for the code.
            self._stop_at_challenge(login_html, password_sent=True)
        if self._looks_like_login_page(login_response, html=login_html):
            error = self._extract_login_error(login_html)
            if self._playwright_allowed():
                try:
                    return self._login_with_playwright()
                except Exception as exc:  # pragma: no cover - best-effort fallback
                    detail = error or str(exc)
                    raise NinovaAuthError(
                        f"Ninova login failed: {detail}. "
                        "Check username/password, or install playwright fallback: "
                        'pip install "itu-mcp[playwright]" && playwright install chromium'
                    ) from exc
            raise NinovaAuthError(
                f"Ninova login failed: {error or 'unknown error'}. "
                "If credentials are correct, ITU may require browser login "
                "(2FA/CAPTCHA) or the form layout changed."
            )

        self._throttle()
        try:
            with self.without_sign_in():
                dashboard = self._safe_request(
                    "GET", self._dashboard_url(), allowed_hosts=ninova_flow, timeout=DEFAULT_TIMEOUT,
                    retry=False,
                )
        except SsoRedirectLoopError as exc:
            return self._finish_after_loop(exc)
        dashboard_html = self._decode_response(dashboard)
        if self._looks_like_login_page(dashboard, html=dashboard_html):
            raise NinovaAuthError(
                "Login completed but Ninova redirected back to the login page. "
                "Credentials may be wrong, or the session cookie was not accepted."
            )

        return self._finish_sign_in("requests")

    def _playwright_allowed(self) -> bool:
        return os.getenv("NINOVA_DISABLE_PLAYWRIGHT_FALLBACK") not in {"1", "true", "TRUE"}

    def _login_with_playwright(self) -> dict[str, Any]:
        try:
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover - optional fallback
            raise NinovaAuthError("Playwright fallback is unavailable.") from exc

        with sync_playwright() as playwright:  # pragma: no cover - login fallback
            browser = None
            try:
                launch_kwargs = {"headless": True}
                try:
                    browser = playwright.chromium.launch(channel="chrome", **launch_kwargs)
                except Exception:
                    browser = playwright.chromium.launch(**launch_kwargs)
                context = browser.new_context(
                    user_agent=DEFAULT_HEADERS["User-Agent"],
                    locale="tr-TR",
                )
                page = context.new_page()
                page.goto(self._entry_login_url(), wait_until="domcontentloaded", timeout=60000)
                # Never type the password into a page on any other host.
                self._require_sso_login_url(page.url)
                page.locator("#ContentPlaceHolder1_tbUserName").fill(self.credentials.username)
                page.locator("#ContentPlaceHolder1_tbPassword").fill(self.credentials.password)
                page.locator("#ContentPlaceHolder1_btnLogin").click()
                try:
                    page.wait_for_url(
                        lambda url: "girisv3.itu.edu.tr/Login.aspx" not in url,
                        timeout=60000,
                    )
                except PlaywrightTimeoutError as exc:
                    error_text = clean_text(page.locator("body").inner_text())[:300]
                    raise NinovaAuthError(f"Ninova login failed: {error_text}") from exc

                cookies = context.cookies()
                session = self._build_session()
                for cookie in cookies:
                    session.cookies.set(
                        cookie["name"],
                        cookie["value"],
                        domain=cookie.get("domain"),
                        path=cookie.get("path", "/"),
                    )
                with self._use_session(session):
                    return self._finish_sign_in("playwright")
            finally:
                if browser is not None:
                    browser.close()

    def ensure_logged_in(self, *, verify: bool = False) -> dict[str, Any]:
        if self.last_login_at is None:
            mark = self.session_mark()
            with self._login_lock:
                if self.last_login_at is not None or self.use_newer_session(mark):
                    return self.session_info()
                self._raise_shared_failure(mark)
                return self.login()
        if verify:
            mark = self.session_mark()
            if not self.is_authenticated():
                return self.renew_session(mark)
        self._persist_session()
        return self.session_info()

    def is_authenticated(self) -> bool:
        self._throttle()
        response = self._safe_request(
            "GET",
            self._dashboard_url(),
            allowed_hosts=self._ninova_flow_hosts(),
            timeout=DEFAULT_TIMEOUT,
        )
        html = self._decode_response(response)
        return not self._looks_like_login_page(response, html=html)

    def session_info(self) -> dict[str, Any]:
        return {
            "base_url": self.base_url,
            "username": self.credentials.username,
            "last_login_at": self.last_login_at,
            "login_method": self.login_method,
            # One cookie name can be set for several hosts; each is named once.
            "cookie_names": sorted({cookie.name for cookie in self.session.cookies}),
            "request_delay_ms": int(self._min_request_interval * 1000),
            "session_persist": session_persist_enabled(),
            "session_path": str(self.session_path) if session_persist_enabled() else None,
        }

    def _internal_hosts(self) -> frozenset[str]:
        """Every host this client may contact from its own fixed code paths.

        Tool arguments never reach these: a URL or path coming from a tool is
        limited to the Ninova host by ``ninova_url``.
        """
        return (
            frozenset({self.ninova_host, SSO_LOGIN_HOST, PORTAL_HOST, OBS_HOST, HELP_DESK_HOST})
            | extra_sso_hosts()
        )

    def _ninova_flow_hosts(self) -> frozenset[str]:
        """Hosts a Ninova request may pass through: Ninova and the sign-on page."""
        return frozenset({self.ninova_host, SSO_LOGIN_HOST}) | extra_sso_hosts()

    def _check_host(self, url: str, allowed_hosts: Collection[str]) -> RequestTarget:
        """Raise NinovaError unless ``url`` is HTTPS on exactly one of ``allowed_hosts``.

        The host is read from the URL the HTTP library will send, so a URL
        that ``urlparse`` and the HTTP library read differently cannot pass.
        """
        try:
            return require_https_host(url, allowed_hosts)
        except ValueError as exc:
            raise NinovaError(
                f"URL is not allowed: {exc} Only these hosts are permitted here: "
                f"{', '.join(sorted(allowed_hosts))}. If the İTÜ sign-on flow now passes through "
                f"another itu.edu.tr host, the operator can add it with {EXTRA_SSO_HOSTS_ENV}."
            ) from exc

    def _check_domain(self, url: str) -> None:
        """Raise NinovaError if the URL is not one of the exact internal İTÜ hosts."""
        self._check_host(url, self._internal_hosts())

    def _require_sso_login_url(self, url: str) -> str:
        """Return the sign-on URL that may receive the password, or raise."""
        try:
            target = require_https_host(url, {SSO_LOGIN_HOST})
        except ValueError as exc:
            raise NinovaAuthError(
                "The login form was not served by the İTÜ sign-on host "
                f"({SSO_LOGIN_HOST}). The password was not sent."
            ) from exc
        if not urlparse(target.url).path.lower().endswith(SSO_LOGIN_PATH):
            raise NinovaAuthError(
                "The login form was not served from the İTÜ sign-on page. The password was not sent."
            )
        return target.url

    def ninova_url(self, url_or_path: str) -> str:
        """Turn a tool-supplied URL or path into a Ninova URL, or raise.

        This is the only way a tool argument becomes a request URL. The host
        must be the configured Ninova host exactly: no other İTÜ host, no
        port, no user information.
        """
        try:
            if isinstance(url_or_path, str) and url_or_path.startswith("//"):
                # A scheme-relative reference names a host of its own.
                raise ValueError("a path must not start with '//'.")
            url = normalize_url(url_or_path, self.base_url)
            require_https_host(url, {self.ninova_host})
        except ValueError as exc:
            raise NinovaError(
                f"Only https://{self.ninova_host} URLs and Ninova paths are accepted here: {exc}"
            ) from exc
        return url

    def _require_final_host(self, response: requests.Response, host: str) -> None:
        try:
            require_https_host(response.url, {host})
        except ValueError as exc:
            response.close()
            raise NinovaError(
                f"The request ended on another host than {host}; the response was discarded."
            ) from exc

    def _safe_request(
        self,
        method: str,
        url: str,
        *,
        allowed_hosts: Collection[str] | None = None,
        body_hosts: Collection[str] | None = None,
        retry: bool = True,
        **kwargs: Any,
    ) -> requests.Response:
        """Request an allowlisted URL and validate each redirect before use.

        ``allowed_hosts`` defaults to the internal host set. ``body_hosts``
        limits which hosts may receive a request body (see http_security).
        A GET that meets a network error or a 502/503/504 is tried again
        (``retry_transient_get``) unless ``retry`` is false; the sign-in
        passes false, so a login is never repeated on its own.
        """
        mark = self.session_mark()
        hosts = frozenset(allowed_hosts) if allowed_hosts is not None else self._internal_hosts()

        def validate(candidate: str) -> None:
            self._check_host(candidate, hosts)

        def send_once() -> requests.Response:
            # The session is read on each call: a fresh login replaces it.
            session = self._active_session()
            response = request_with_safe_redirects(
                session,
                method,
                url,
                validate_url=validate,
                body_hosts=body_hosts,
                repeat_limit=REDIRECT_REPEAT_LIMIT,
                **kwargs,
            )
            if session is self.session:
                self._session_worked = response.status_code < 400 and not LOGIN_URL_RE.search(str(response.url))
            return response

        def send() -> requests.Response:
            return retry_transient_get(send_once, method) if retry else send_once()

        try:
            return send()
        except requests.TooManyRedirects as exc:
            _log_redirect_loop(method, exc)
            self._session_worked = False
            if method.upper() != "GET" or self._recovering_redirect_loop:
                raise SsoRedirectLoopError(
                    f"ITU request failed safely: {without_queries(exc)}",
                    retry_after_seconds=LOOP_RETRY_AFTER_SECONDS,
                ) from exc
            loop_error = exc
        except requests.RequestException as exc:
            raise NinovaError(f"ITU request failed safely: {without_queries(exc)}") from exc
        return self._recover_from_loop(send, method, loop_error, mark)

    def _recover_from_loop(
        self,
        send: Callable[[], requests.Response],
        method: str,
        loop_error: requests.TooManyRedirects,
        mark: tuple[int, int],
    ) -> requests.Response:
        """Repeat a GET that looped: with the same cookies first, then on a new session.

        Ninova can refuse valid cookies for a few seconds, so they get a short
        wait and one more try. With stale cookies the İTÜ sign-on and Ninova
        keep sending the request to each other instead of showing the login
        form, so the login-page check in get() never fires and every later
        request on this session loops the same way. Then a session saved by
        another process is used, or one fresh login is made. That login sends
        the password, so it is made at most once per cooldown.
        """
        in_cooldown = self._redirect_recovery_blocked_until > time.monotonic()
        try:
            if self._settle(1 if in_cooldown else len(SETTLE_DELAYS_SECONDS)):
                try:
                    return send()
                except requests.TooManyRedirects as exc:
                    _log_redirect_loop(method, exc)
            with self._login_lock:
                if not self.use_newer_session(mark):
                    self._raise_shared_failure(mark)
                    wait = self._redirect_recovery_blocked_until - time.monotonic()
                    if wait > 0:
                        raise SsoRedirectLoopError(
                            "ITU request failed safely: Ninova and the İTÜ sign-on are still redirecting to each "
                            f"other. The next automatic sign-in is allowed in {math.ceil(wait)} s; "
                            f"refresh_session(force=true) signs in now. ({without_queries(loop_error)})",
                            retry_after_seconds=math.ceil(wait),
                        ) from loop_error
                    self._redirect_recovery_blocked_until = time.monotonic() + REDIRECT_RECOVERY_COOLDOWN_SECONDS
                    self.login(force=True)
            return send()
        except requests.TooManyRedirects as exc:
            _log_redirect_loop(method, exc)
            self._session_worked = False
            raise SsoRedirectLoopError(
                "ITU request failed safely: Ninova and the İTÜ sign-on kept redirecting to each "
                f"other even after a fresh login ({without_queries(exc)}).",
                retry_after_seconds=LOOP_RETRY_AFTER_SECONDS,
            ) from loop_error
        except requests.RequestException as exc:
            raise NinovaError(f"ITU request failed safely: {without_queries(exc)}") from exc

    def get(self, url_or_path: str, *, stream: bool = False) -> requests.Response:
        # Validated before anything is sent, including the login request.
        url = self.ninova_url(url_or_path)
        hosts = self._ninova_flow_hosts()
        self.ensure_logged_in()
        mark = self.session_mark()
        self._throttle()
        response = self._safe_request(
            "GET", url, allowed_hosts=hosts, timeout=DEFAULT_TIMEOUT, stream=stream
        )
        is_login_page = (
            self._looks_like_login_page(response, html="")
            if stream
            else self._looks_like_login_page(response)
        )
        if is_login_page:
            self.renew_session(mark)
            self._throttle()
            response = self._safe_request(
                "GET", url, allowed_hosts=hosts, timeout=DEFAULT_TIMEOUT, stream=stream
            )
            if self._looks_like_login_page(response, html="" if stream else None):
                response.close()
                raise NinovaAuthError(
                    "Ninova kept returning the login page after a fresh login. "
                    "Call refresh_session(force=true) and try again."
                )
        # A Ninova page must not be able to bounce an authenticated read to
        # another host and have that host's answer returned as the result.
        self._require_final_host(response, self.ninova_host)
        raise_for_status(response)
        return response

    def get_html(self, url_or_path: str) -> tuple[str, requests.Response]:
        response = self.get(url_or_path, stream=False)
        html = self._decode_response(response)
        return html, response

    # -- portal.itu.edu.tr -------------------------------------------------

    PORTAL_BASE_URL = "https://portal.itu.edu.tr"

    def get_help_desk_html(self, url: str) -> tuple[str, requests.Response]:
        """Fetch a help desk page with the SSO session.

        Internal use only: callers build ``url`` from a validated ticket ID.
        The first request must go to the help desk host itself.
        """
        self._check_host(url, {HELP_DESK_HOST})
        self.ensure_logged_in()
        mark = self.session_mark()
        self._throttle()
        response = self._safe_request("GET", url, timeout=DEFAULT_TIMEOUT)
        if self._looks_like_login_page(response):
            self.renew_session(mark)
            self._throttle()
            response = self._safe_request("GET", url, timeout=DEFAULT_TIMEOUT)
        raise_for_status(response)
        return self._decode_response(response), response

    def get_portal_html(self, path: str = "/apps/default/") -> tuple[str, str]:
        """Fetch an İTÜ Portal page (uses the same SSO session as Ninova).

        Returns ``(html, final_url)``.
        """
        url = f"{self.PORTAL_BASE_URL}{path}" if path.startswith("/") else path
        self._check_host(url, {PORTAL_HOST})
        self.ensure_logged_in()
        mark = self.session_mark()
        self._throttle()
        response = self._safe_request("GET", url, timeout=DEFAULT_TIMEOUT)
        self._check_domain(response.url)
        if self._looks_like_login_page(response):
            self.renew_session(mark)
            self._throttle()
            response = self._safe_request("GET", url, timeout=DEFAULT_TIMEOUT)
            self._check_domain(response.url)
        raise_for_status(response)
        html = self._decode_response(response)
        return html, response.url

    def post_multipart(
        self,
        url_or_path: str,
        *,
        data: dict[str, str],
        files: list[tuple[str, tuple[str, bytes, str]]],
        referer: str | None = None,
        timeout: int = 120,
    ) -> requests.Response:
        """POST a multipart ASP.NET WebForms submission (assignment upload).

        The target must be on the Ninova host, and the body is never sent to
        any other host, not even through a redirect.
        """
        url = self.ninova_url(url_or_path)
        hosts = self._ninova_flow_hosts()
        self.ensure_logged_in()
        mark = self.session_mark()
        headers = {"Referer": referer or url}
        request_options: dict[str, Any] = {
            "data": data,
            "files": files or None,
            "headers": headers,
            "allowed_hosts": hosts,
            "body_hosts": {self.ninova_host},
            "timeout": timeout,
        }
        self._throttle()
        response = self._safe_request("POST", url, **request_options)
        if self._looks_like_login_page(response):
            self.renew_session(mark)
            self._throttle()
            response = self._safe_request("POST", url, **request_options)
        if not self._looks_like_login_page(response):
            self._require_final_host(response, self.ninova_host)
        raise_for_status(response)
        return response
