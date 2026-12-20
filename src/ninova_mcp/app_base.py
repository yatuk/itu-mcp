"""Shared state of ``NinovaMcpApp``: state paths, caches and the lazy clients.

The tool methods live in the ``app_*`` mixin modules and reach everything
here through ``self``.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .cache import TtlCache, parse_ttl_seconds
from .compact import maybe_compact
from .private_io import ensure_private_dir

if TYPE_CHECKING:
    from .archive_client import ItuArchiveClient
    from .proquest_client import ProQuestClient
    from .article_search import ArticleSearchClient
    from .client import NinovaClient
    from .community_data import CrossCheckDataClient
    from .library_client import LibraryClient
    from .library_databases import LibraryDatabasesClient
    from .mail_client import ItuMailClient
    from .moodle_client import MoodleClient
    from .obs_client import ObsClient, ObsPublicClient
    from .official_equivalences import OfficialEquivalences
    from .pool_account import PhysicsPoolClient
    from .pool_client import PoolSiteClient
    from .hocametre import HocametreClient
    from .public_client import ItuPublicClient

DEFAULT_COURSE_CACHE_TTL_SECONDS = 60.0
COURSES_CACHE_KEY = "courses"


def server_namespace() -> Any:
    """Return ``ninova_mcp.server``, looked up when called.

    ``ninova_mcp.server`` is the public surface of this package, and the tests
    replace names on it: ``load_ninova_env`` so no ``.env`` file is read, a
    client class so a test can prove no client gets built, and
    ``match_upload_slot``. Code that moved out of ``server.py`` reaches those
    names through this function, so such a patch still takes effect.

    The import is inside the function on purpose. ``server`` imports this
    module, so a module-level import would be circular, and the names have to
    be read at call time anyway for a patch to be seen.
    """
    from . import server

    return server


class AppBase:
    """State and clients shared by every tool mixin.

    Clients are built on first use. Their classes and ``load_ninova_env`` are
    read from ``ninova_mcp.server`` (see ``server_namespace``).
    """

    def __init__(self) -> None:
        server_namespace().load_ninova_env()
        self._client: NinovaClient | None = None
        self._obs: ObsClient | None = None
        self._obs_public: ObsPublicClient | None = None
        self._itu_public: ItuPublicClient | None = None
        self._library: LibraryClient | None = None
        self._library_databases: LibraryDatabasesClient | None = None
        self._articles: ArticleSearchClient | None = None
        self._proquest: ProQuestClient | None = None
        self._moodle: MoodleClient | None = None
        self._pool: PoolSiteClient | None = None
        self._physics_pool: PhysicsPoolClient | None = None
        self._hocametre: HocametreClient | None = None
        self._mail: ItuMailClient | None = None
        self._archive: ItuArchiveClient | None = None
        self._prereq_crosscheck: CrossCheckDataClient | None = None
        # One lock for every lazy client property below. The remote HTTP
        # transport dispatches these synchronous tool methods to a thread
        # pool, so two concurrent requests can otherwise both observe a
        # None client and each construct their own — each running its own
        # independent login, with whichever assignment lands last silently
        # orphaning the other's session (a leak) while callers still holding
        # the orphaned reference continue against a disconnected cookie jar.
        # Contention is negligible since this only runs once per client.
        # RLock, not Lock: obs's property constructs its client while still
        # holding the lock, and does so by reading self.client — which would
        # otherwise try to re-acquire the same lock on the same thread.
        self._client_lock = threading.RLock()
        state_root = os.getenv("NINOVA_STATE_DIR") or str(Path.home() / ".ninova_state")
        self.state_dir = Path(state_root)
        self.snapshot_dir = self.state_dir / "snapshots"
        self.tracking_state_path = self.state_dir / "tracking-state.json"
        ensure_private_dir(self.state_dir)
        ensure_private_dir(self.snapshot_dir)
        course_ttl = parse_ttl_seconds(
            os.getenv("NINOVA_COURSE_CACHE_TTL_SECONDS"),
            DEFAULT_COURSE_CACHE_TTL_SECONDS,
        )
        # Named after its first use, but this is the app's general TTL cache.
        # Besides the course list it holds the Portal homepage ("portal_home")
        # and parsed help tickets ("help_ticket:<id>"), all with the same TTL.
        self._course_cache: TtlCache[Any] = TtlCache(course_ttl)
        self._course_cache_ttl_seconds = course_ttl

    @property
    def client(self) -> NinovaClient:
        if self._client is None:
            with self._client_lock:
                if self._client is None:
                    self._client = server_namespace().NinovaClient()
        return self._client

    @property
    def obs(self) -> ObsClient:
        if self._obs is None:
            with self._client_lock:
                if self._obs is None:
                    self._obs = server_namespace().ObsClient(ninova_client=self.client)
        return self._obs

    @property
    def obs_public(self) -> ObsPublicClient:
        if self._obs_public is None:
            with self._client_lock:
                if self._obs_public is None:
                    # Public OBS tools must work without credentials and must
                    # not send authenticated SSO cookies to no-auth endpoints.
                    self._obs_public = server_namespace().ObsPublicClient()
        return self._obs_public

    @property
    def itu_public(self) -> ItuPublicClient:
        if self._itu_public is None:
            with self._client_lock:
                if self._itu_public is None:
                    self._itu_public = server_namespace().ItuPublicClient()
        return self._itu_public

    @property
    def library(self) -> LibraryClient:
        if self._library is None:
            with self._client_lock:
                if self._library is None:
                    self._library = server_namespace().LibraryClient()
        return self._library

    @property
    def proquest(self) -> ProQuestClient:
        if self._proquest is None:
            with self._client_lock:
                if self._proquest is None:
                    self._proquest = server_namespace().ProQuestClient()
        return self._proquest

    @property
    def articles(self) -> ArticleSearchClient:
        if self._articles is None:
            with self._client_lock:
                if self._articles is None:
                    self._articles = server_namespace().ArticleSearchClient()
        return self._articles

    @property
    def library_databases(self) -> LibraryDatabasesClient:
        if self._library_databases is None:
            with self._client_lock:
                if self._library_databases is None:
                    self._library_databases = server_namespace().LibraryDatabasesClient()
        return self._library_databases

    @property
    def moodle(self) -> MoodleClient:
        if self._moodle is None:
            with self._client_lock:
                if self._moodle is None:
                    self._moodle = server_namespace().MoodleClient()
        return self._moodle

    @property
    def pool(self) -> PoolSiteClient:
        if self._pool is None:
            with self._client_lock:
                if self._pool is None:
                    self._pool = server_namespace().PoolSiteClient()
        return self._pool

    @property
    def physics_pool(self) -> PhysicsPoolClient:
        if self._physics_pool is None:
            with self._client_lock:
                if self._physics_pool is None:
                    self._physics_pool = server_namespace().PhysicsPoolClient(
                        student_number=self._student_number,
                        syllabus_documents=lambda code: self.pool.list_documents(code),
                    )
        return self._physics_pool

    def _official_equivalences(self) -> OfficialEquivalences:
        """The equivalence table of the student's program; nothing is read until it is asked."""
        from .official_equivalences import OfficialEquivalences, load_student_table

        return OfficialEquivalences(lambda: load_student_table(self.obs, lambda: self.obs_public))

    def _student_number(self) -> str:
        """The configured student number, else the one on the student's OBS record."""
        configured = (os.getenv("NINOVA_OBS_STUDENT_NUMBER") or "").strip()
        if configured:
            return configured
        programs = self.obs.list_programs().get("ogrenciProgramBilgiListesi") or []
        numbers = {str(item.get("ogrenciNo") or "").strip() for item in programs if isinstance(item, dict)} - {""}
        # More than one is ambiguous; the caller then asks for the setting.
        return numbers.pop() if len(numbers) == 1 else ""

    @property
    def hocametre(self) -> HocametreClient:
        if self._hocametre is None:
            with self._client_lock:
                if self._hocametre is None:
                    self._hocametre = server_namespace().HocametreClient()
        return self._hocametre

    @property
    def mail(self) -> ItuMailClient:
        if self._mail is None:
            with self._client_lock:
                if self._mail is None:
                    self._mail = server_namespace().ItuMailClient()
        return self._mail

    @property
    def archive(self) -> ItuArchiveClient:
        if self._archive is None:
            with self._client_lock:
                if self._archive is None:
                    self._archive = server_namespace().ItuArchiveClient()
        return self._archive

    @property
    def prereq_crosscheck(self) -> CrossCheckDataClient:
        if self._prereq_crosscheck is None:
            with self._client_lock:
                if self._prereq_crosscheck is None:
                    self._prereq_crosscheck = server_namespace().CrossCheckDataClient()
        return self._prereq_crosscheck

    def invalidate_caches(self) -> None:
        self._course_cache.clear()
        if self._obs_public is not None:
            self._obs_public._cache.clear()
        if self._itu_public is not None:
            self._itu_public._cache.clear()
        if self._library is not None:
            self._library._cache.clear()
        if self._articles is not None:
            self._articles._cache.clear()
        if self._library_databases is not None:
            self._library_databases._cache.clear()
        if self._moodle is not None:
            self._moodle._cache.clear()
        if self._pool is not None:
            self._pool._cache.clear()
        if self._physics_pool is not None:
            self._physics_pool._cache.clear()
        if self._hocametre is not None:
            self._hocametre._cache.clear()
        for name in ("_itu_akademi", "_itu_parttime"):
            client = getattr(self, name, None)
            if client is not None:
                client._cache.clear()
        if self._archive is not None:
            self._archive._cache.clear()
        if self._prereq_crosscheck is not None:
            self._prereq_crosscheck._cache.clear()

    def _out(self, payload: dict[str, Any], compact: bool = False) -> dict[str, Any]:
        # Per-call compact=True wins; otherwise honor NINOVA_COMPACT_DEFAULT.
        from .compact import compact_default_enabled

        enabled = True if compact else compact_default_enabled()
        return maybe_compact(payload, compact=enabled)
