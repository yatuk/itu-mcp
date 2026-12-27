"""Recognise a CAPTCHA or a second sign-in step on the İTÜ sign-on page.

İTÜ asks for neither today. If that changes, the password must not be sent
again and again against a page that wants a person. Only real page elements
count: the form already has hidden fields named "Code" and "Verifier", and a
notice on the page may mention a code without asking for one.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from .parsing import make_soup

Challenge = Literal["captcha", "second_factor"]

_CAPTCHA_SELECTORS = (
    ".g-recaptcha", ".h-captcha", ".cf-turnstile",
    "iframe[src*='recaptcha']", "iframe[src*='hcaptcha.com']", "iframe[src*='challenges.cloudflare.com']",
    "script[src*='recaptcha']", "script[src*='hcaptcha.com']", "script[src*='challenges.cloudflare.com']",
)
_CAPTCHA_FIELD_RE = re.compile(r"captcha|guvenlikkod|securitycode", re.IGNORECASE)
_CODE_FIELD_RE = re.compile(
    r"otp|totp|mfa|2fa|twofactor|(?:sms|dogrulama|onay|verification|authenticator)_?(?:kod|code)|onetimecode",
    re.IGNORECASE,
)
_NOT_TYPED = {"hidden", "submit", "button", "image", "checkbox", "radio", "reset"}


def find_challenge(html: str) -> Challenge | None:
    """What the page asks a person for besides username and password, or ``None``."""
    soup = make_soup(html)
    if any(soup.select_one(selector) for selector in _CAPTCHA_SELECTORS):
        return "captcha"
    typed: list[Any] = [
        field for field in soup.select("input") if str(field.get("type") or "text").lower() not in _NOT_TYPED
    ]
    names = [f"{field.get('name') or ''} {field.get('id') or ''}" for field in typed]
    if any(_CAPTCHA_FIELD_RE.search(name) for name in names):
        return "captcha"
    if any(str(field.get("autocomplete") or "").lower() == "one-time-code" for field in typed):
        return "second_factor"
    return "second_factor" if any(_CODE_FIELD_RE.search(name) for name in names) else None


def challenge_message(challenge: Challenge, *, password_sent: bool) -> str:
    asked = "a CAPTCHA" if challenge == "captcha" else "a second sign-in step (a code)"
    sent = (
        "The password was sent once and is not sent again on its own."
        if password_sent else "The password was not sent."
    )
    return (
        f"The İTÜ sign-on page asks for {asked}, which only a person can answer. {sent} "
        "Ninova, OBS and Portal tools cannot sign in until İTÜ stops asking; mail, Moodle and the public "
        "tools do not use this page. Open https://ninova.itu.edu.tr in a browser to see what İTÜ asks for. "
        "refresh_session(force=true) tries again."
    )
