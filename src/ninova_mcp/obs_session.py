"""Session, JWT and request core of the OBS student API.

OBS is a Vue SPA. Auth reuses the same İTÜ SSO cookies as Ninova, then
exchanges them for a short-lived JWT via ``/ogrenci/auth/jwt``.
"""

from __future__ import annotations

import base64
import json
import math
import os
import threading
import time
from typing import Any
from urllib.parse import urlparse

import requests

from .client import NinovaAuthError, NinovaClient, NinovaError
from .obs_errors import ObsError
from .obs_identity import (
    STUDENT_NUMBER_ENV,
    choose_identity,
    identity_options,
    is_identity_page,
    page_outline,
    same_site,
)

DEFAULT_OBS_BASE_URL = "https://obs.itu.edu.tr"
JWT_PATH = "/ogrenci/auth/jwt"
# A stale SSO session is renewed with a full sign-in at most this often, so a
# login page that keeps coming back cannot make the password go out repeatedly.
JWT_RELOGIN_COOLDOWN_SECONDS = 300.0
# A new token is fetched this long before the old one expires.
JWT_EXPIRY_MARGIN_SECONDS = 60.0
# These say OBS is busy or down, not that the session died: signing in again would not help.
_OUTAGE_STATUSES = frozenset({429, 502, 503, 504})
STUDENT_HOME = "/ogrenci/"


class ObsSessionCore:
    """SSO session, short-lived JWT and the authorised request core."""

    def __init__(
        self,
        ninova_client: NinovaClient | None = None,
        base_url: str | None = None,
    ) -> None:
        self.base_url = (
            base_url or os.getenv("NINOVA_OBS_BASE_URL") or DEFAULT_OBS_BASE_URL
        ).rstrip("/")
        parsed_base = urlparse(self.base_url)
        if parsed_base.scheme != "https" or (parsed_base.hostname or "").lower() != "obs.itu.edu.tr":
            raise ObsError("NINOVA_OBS_BASE_URL must be https://obs.itu.edu.tr")
        self._ninova = ninova_client
        self._jwt: str | None = None
        self._jwt_obtained_at: float | None = None
        self._jwt_relogin_at: float | None = None
        # One thread fetches a token at a time; the count tells those that
        # waited that a new one is there. ``_sent`` remembers per thread the
        # count its last request was sent with.
        self._jwt_lock = threading.RLock()
        self._jwt_count = 0
        self._sent = threading.local()
        self._jwt_ttl_seconds = float(os.getenv("NINOVA_OBS_JWT_TTL_SECONDS") or "1500")

    @property
    def ninova(self) -> NinovaClient:
        if self._ninova is None:
            self._ninova = NinovaClient()
        return self._ninova

    @property
    def session(self) -> requests.Session:
        return self.ninova.session

    def _safe_request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        return self.ninova._safe_request(method, url, **kwargs)

    def ensure_ready(self) -> dict[str, Any]:
        """Ensure Ninova/SSO session exists and the OBS JWT is genuinely valid.

        Forces a real verification and a fresh token rather than trusting
        cached state, since callers use this to answer "can I reach OBS right
        now", not "did we think so up to ``_jwt_ttl_seconds`` ago". A stale
        Ninova session or an expired JWT does not reliably surface as a
        clean error from OBS (see ``_looks_like_obs_login_page``), so a soft
        check here would keep reporting success after access has quietly died.
        """
        self.ninova.ensure_logged_in(verify=True)
        self._open_student_home()
        token = self._get_jwt(force=True)
        return {
            "obs_base_url": self.base_url,
            "jwt_present": bool(token),
            "login_method": self.ninova.login_method,
        }

    def _open_student_home(self) -> None:
        """Open the student home, opening one student record first when OBS asks which.

        An account with several records gets the "Kimlik Seçim" page here and
        no JWT until one of them is opened.
        """
        response = self._safe_request("GET", self.base_url + STUDENT_HOME, timeout=30)
        html = getattr(response, "text", None)
        if not is_identity_page(html):
            return
        option = choose_identity(identity_options(html, response.url), os.getenv(STUDENT_NUMBER_ENV))
        unreadable = (
            "OBS kimlik seçim ekranı beklenen biçimde değil, kayıt açılamadı. Bu çıktıyı "
            "https://github.com/yatuk/itu-mcp/issues adresine ekleyin (yazılar ve numaralar gizlenmiştir):\n"
        )
        if not option.href or not same_site(option.href, self.base_url):
            raise ObsError(unreadable + page_outline(html))
        chosen = self._safe_request("GET", option.href, timeout=30)
        if is_identity_page(getattr(chosen, "text", None)):
            raise ObsError(unreadable + page_outline(html))

    def _looks_like_obs_login_page(self, response: requests.Response) -> bool:
        """True if OBS answered with the İTÜ SSO login page instead of data.

        A dead session commonly does not surface as 401/403 here: OBS (or
        the SSO gateway in front of it) can return HTTP 200 with the login
        page's HTML body. Treating that as a normal response means a stale
        session silently returns login-page markup as if it were the
        requested data, instead of a diagnosable error.
        """
        content_type = (response.headers.get("Content-Type") or "").lower()
        if "json" in content_type:
            return False
        text = response.text
        if not text or text.lstrip()[:1] in {"{", "["}:
            return False
        return self.ninova._looks_like_login_page(response, html=text)

    def _cached_jwt(self) -> str | None:
        """The stored token while it is good. Read once: another thread may clear it."""
        token, obtained_at = self._jwt, self._jwt_obtained_at
        if token and obtained_at is not None and time.time() < self._jwt_good_until(token, obtained_at):
            return token
        return None

    def _store_jwt(self, token: str, now: float) -> str:
        self._jwt_obtained_at = now
        self._jwt = token
        self._jwt_count += 1
        return token

    def _get_jwt(self, *, force: bool = False) -> str:
        count = self._jwt_count
        if not force and (token := self._cached_jwt()):
            return token
        with self._jwt_lock:
            # Another thread may have fetched a token while this one waited.
            if (not force or self._jwt_count != count) and (token := self._cached_jwt()):
                return token
            return self._mint_jwt()

    def _mint_jwt(self) -> str:
        now = time.time()
        self.ninova.ensure_logged_in()
        mark = self.ninova.session_mark() if isinstance(self.ninova, NinovaClient) else None
        response = self._request_jwt()
        if (
            mark is not None
            and self._is_stale_sso_answer(response)
            and self.ninova.use_newer_session(mark)
        ):
            # Another thread or process signed in meanwhile: no password needed.
            response = self._request_jwt()
        renewed = False
        if self._is_stale_sso_answer(response) and self._may_relogin(now):
            # The Ninova session can look alive while the İTÜ SSO session
            # behind OBS has expired: OBS then answers the token request with
            # the sign-in page, an empty body or an error status. A full
            # sign-in renews both, once. Every OBS-backed tool shares this
            # client, so one renewal serves them all.
            renewed = True
            self._jwt_relogin_at = now
            self.ninova.login(force=True)
            response = self._request_jwt()
        return self._store_jwt(self._jwt_from_response(response, renewed=renewed, now=now), now)

    def _request_jwt(self) -> requests.Response:
        self._open_student_home()
        return self._safe_request("GET", self.base_url + JWT_PATH, timeout=30)

    def _new_token_works(self) -> bool:
        """Fetch a new token with the session at hand. Never signs in."""
        with self._jwt_lock, self.ninova.without_sign_in():
            try:
                response = self._request_jwt()
            except NinovaError:
                return False
            if response.status_code != 200 or self._is_stale_sso_answer(response):
                return False
            self._store_jwt(response.text.strip().strip('"'), time.time())
            return True

    def _is_stale_sso_answer(self, response: requests.Response) -> bool:
        """The token request got no token for a reason a new sign-in can fix."""
        if response.status_code in _OUTAGE_STATUSES:
            return False
        if response.status_code != 200 or not response.text.strip():
            return True
        token = response.text.strip().strip('"')
        return token.count(".") < 2 or self._looks_like_obs_login_page(response)

    def _may_relogin(self, now: float) -> bool:
        last = self._jwt_relogin_at
        return last is None or now - last >= JWT_RELOGIN_COOLDOWN_SECONDS

    def _jwt_good_until(self, token: str, obtained_at: float) -> float:
        """When to replace the token: its own expiry (less a margin) or the configured age."""
        limit = obtained_at + self._jwt_ttl_seconds
        expiry = _jwt_expiry(token)
        # An expiry at or before the time it was obtained means the clocks
        # differ; following it would fetch a token for every request.
        if expiry is not None and expiry - JWT_EXPIRY_MARGIN_SECONDS > obtained_at:
            limit = min(limit, expiry - JWT_EXPIRY_MARGIN_SECONDS)
        return limit

    def _renewal_note(self, *, renewed: bool, now: float) -> str:
        """What was already tried, and what is left for the user to do."""
        if renewed:
            return (
                "The session was renewed automatically and the request repeated, without success. "
                "OBS may be down: open https://obs.itu.edu.tr/ogrenci/ in a browser to check, and try again later."
            )
        wait = JWT_RELOGIN_COOLDOWN_SECONDS - (now - self._jwt_relogin_at) if self._jwt_relogin_at is not None else 0
        if wait > 0:
            return (
                "The session was already renewed automatically a short while ago; the next automatic sign-in "
                f"is allowed in {math.ceil(wait)} s. Call refresh_session(force=true) to sign in now."
            )
        return "OBS looks busy or down. Try again in a few minutes."

    def _jwt_from_response(self, response: requests.Response, *, renewed: bool, now: float) -> str:
        """The token in the JWT endpoint's answer, or an auth error when it holds none."""
        if response.status_code != 200 or not response.text.strip():
            raise NinovaAuthError(
                f"Could not obtain OBS JWT (HTTP {response.status_code}). "
                + self._renewal_note(renewed=renewed, now=now)
            )
        token = response.text.strip().strip('"')
        # A dead Ninova session can make this endpoint return the SSO login
        # page's HTML instead of a token; a bare dot-count check would often
        # accept that HTML as a plausible-looking token (page markup easily
        # contains 2+ literal dots), so the login-page shape is checked too.
        if token.count(".") < 2 or self._looks_like_obs_login_page(response):
            raise NinovaAuthError(
                "OBS returned a login page instead of a JWT. "
                + self._renewal_note(renewed=renewed, now=now)
            )
        return token

    def _headers(self) -> dict[str, str]:
        token = self._get_jwt()
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/plain, */*",
            "Referer": self.base_url + STUDENT_HOME,
            "X-Requested-With": "XMLHttpRequest",
        }

    def api_get(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        return self._api_request("GET", path, params=params)

    def _api_request(
        self, method: str, path: str, *, params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        request_options: dict[str, Any] = {"params": params}
        if json_body is not None:
            request_options["json"] = json_body
        if not path.startswith("/"):
            path = "/" + path
        url = self.base_url + path
        response = self._send_authorised(method, url, request_options)
        if response.status_code in {401, 403} or self._looks_like_obs_login_page(response):
            response = self._resend_after_session_refresh(method, url, path, request_options)
        if response.status_code >= 400:
            # Some OBS endpoints return 500 when data is not yet published.
            raise ObsError(f"OBS API {path} failed with HTTP {response.status_code}")
        return _decoded_body(response)

    def _send_authorised(
        self, method: str, url: str, request_options: dict[str, Any],
    ) -> requests.Response:
        """Throttle, then send one request carrying the current JWT."""
        self.ninova._throttle()
        headers = self._headers()
        self._sent.jwt_count = self._jwt_count
        return self._safe_request(
            method,
            url,
            headers=headers,
            **request_options,
            timeout=45,
        )

    def _resend_after_session_refresh(
        self, method: str, url: str, path: str, request_options: dict[str, Any],
    ) -> requests.Response:
        """Re-verify the SSO session, mint a new JWT and send the request once more."""
        # A stale JWT alone doesn't explain a login-page body; the
        # underlying Ninova/SSO session itself is usually what died, so
        # this re-verifies that too rather than just re-minting a token
        # against cookies that are already dead.
        with self._jwt_lock:
            # Skipped when another thread renewed both since this request was sent.
            if self._jwt_count == getattr(self._sent, "jwt_count", self._jwt_count):
                self.ninova.ensure_logged_in(verify=True)
                self._get_jwt(force=True)
        response = self._send_authorised(method, url, request_options)
        if self._looks_like_obs_login_page(response):
            raise ObsError(
                f"OBS API {path} kept returning a login page after refreshing the "
                "session. Call refresh_session, or check access manually at "
                "https://obs.itu.edu.tr/ogrenci/."
            )
        return response


def _jwt_expiry(token: str) -> float | None:
    """The ``exp`` claim of a JWT, read without checking the signature, or ``None``."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return float(claims["exp"])
    except (IndexError, KeyError, TypeError, ValueError):
        return None


def _decoded_body(response: requests.Response) -> Any:
    """JSON when the answer says or looks like JSON, text otherwise, ``None`` when empty."""
    if not response.content:
        return None
    content_type = (response.headers.get("Content-Type") or "").lower()
    if "json" in content_type or response.text[:1] in {"{", "["}:
        return response.json()
    return response.text
