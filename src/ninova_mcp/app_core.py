"""Session tools: login status, forced relogin and the OBS token check."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import requests

from .client import NinovaAuthError, NinovaClient, NinovaError, SignInChallengeError, SsoRedirectLoopError
from .credentials import credentials_available
from .http_security import UnsafeUrlError
from .obs_client import ObsClient, ObsError
from .tool_params import publish_parameter_schema

AuthService = Literal["ninova", "obs"]


class SessionToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies the clients and caches."""

    client: NinovaClient
    obs: ObsClient
    state_dir: Path

    def auth_status(self, service: AuthService = "ninova") -> dict[str, Any]:
        """Login status of Ninova (with the OBS token summary) or of the OBS token alone."""
        if service == "ninova":
            return self._ninova_auth_status()
        if service == "obs":
            return self.obs_auth_status()
        raise ValueError(f"auth_status: unknown service '{service}'; use ninova or obs.")

    def _ninova_auth_status(self) -> dict[str, Any]:
        credentials_present = credentials_available()
        status: dict[str, Any] = {
            "credentials_present": credentials_present,
            "state_dir": str(self.state_dir),
            "course_cache_ttl_seconds": self._course_cache_ttl_seconds,
        }
        if not credentials_present:
            status["authenticated"] = False
            status["message"] = (
                "Set NINOVA_USERNAME and NINOVA_PASSWORD to enable login, "
                "or run `itu-mcp setup`."
            )
            return status

        try:
            session = self.client.ensure_logged_in(verify=True)
            status["authenticated"] = True
            status["session"] = session
        except NinovaAuthError as exc:
            status["authenticated"] = False
            status["message"] = str(exc)
            return status

        try:
            status["obs"] = self.obs.ensure_ready()
        except Exception as exc:  # pragma: no cover - optional subsystem
            status["obs"] = {"jwt_present": False, "error": str(exc)}
        return status

    def refresh_session(self, force: bool = False) -> dict[str, Any]:
        """Check the session and sign in only if it is dead, or always with ``force``."""
        self.invalidate_caches()
        try:
            if not force:
                mark = self.client.session_mark()
                if self._session_works():
                    return {"authenticated": True, "renewed": False, "session": self.client.session_info()}
                if self.client.use_newer_session(mark) and self._session_works():
                    return {"authenticated": True, "renewed": True, "session": self.client.session_info()}
            if force:
                self.client.forget_challenge()
            session = self.client.login(force=True)
        except NinovaError as exc:
            return self._failed_refresh(exc)
        if self._obs is not None:
            # A forced Ninova relogin does nothing for OBS-backed tools on
            # its own: ObsClient caches its JWT independently and, without
            # this, would keep reusing the old token (tied to the now-dead
            # session) until its TTL happens to expire on its own.
            self._obs._jwt = None
            self._obs._jwt_obtained_at = None
        return {
            "authenticated": True,
            "renewed": True,
            "session": session,
        }

    def _session_works(self) -> bool:
        """The Ninova dashboard opens and, if OBS is in use, it gives a new token. Never signs in."""
        return self.client.session_works(settle=True) and (self._obs is None or self._obs._new_token_works())

    def _failed_refresh(self, exc: NinovaError) -> dict[str, Any]:
        cause = exc.__cause__
        if isinstance(exc, SsoRedirectLoopError):
            code = "sso_redirect_loop"
        elif isinstance(exc, SignInChallengeError):
            code = "sign_in_challenge"
        elif isinstance(cause, requests.RequestException) and not isinstance(cause, UnsafeUrlError):
            code = "network_error"
        else:
            code = "login_failed"
        return {
            "authenticated": False,
            "error_code": code,
            "message": str(exc),
            "retry_after_seconds": getattr(exc, "retry_after_seconds", None),
            # A failed sign-in leaves the previous session in place. Without
            # credentials there is no client, so there is none to ask.
            "old_session_still_valid": self._client is not None and self._client.session_works(),
        }

    def obs_auth_status(self) -> dict[str, Any]:
        try:
            ready = self.obs.ensure_ready()
            return {"ok": True, **ready}
        except (NinovaAuthError, ObsError) as exc:
            return {"ok": False, "error": str(exc)}


publish_parameter_schema(SessionToolsMixin.auth_status, service=AuthService)
