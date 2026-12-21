"""İTÜ Kovan tools: list, search, read and download files; quota and shares;
and, unless the operator switched them off, upload, new folder, move, delete
and public links."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from . import kovan_write
from .kovan_client import KovanClient, KovanError, normalize_path
from .local_files import LocalFileError, create_new_file, downloads_dir, resolve_output_dir, safe_download_name
from .operator_settings import max_download_bytes
from .text_extract import MAX_EXTRACT_BYTES, extract_text_from_bytes

_kovan_lock = threading.Lock()


class KovanToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies ``state_dir``."""

    state_dir: Path
    _kovan: KovanClient | None = None

    @property
    def kovan(self) -> KovanClient:
        if self._kovan is None:
            with _kovan_lock:
                if self._kovan is None:
                    self._kovan = KovanClient()
        return self._kovan

    # -- reads -------------------------------------------------------------

    def kovan_list(self, path: str = "/", depth: int = 1) -> dict[str, Any]:
        """List a Kovan folder (depth=1) or describe one item (depth=0)."""
        return self.kovan.list(path, depth=depth)

    def kovan_search(self, query: str, path: str = "/") -> dict[str, Any]:
        """Find files and folders whose name contains ``query``."""
        return self.kovan.search(query, path)

    def kovan_get_quota(self) -> dict[str, Any]:
        """Used and free Kovan storage."""
        return self.kovan.quota()

    def kovan_list_shares(self) -> dict[str, Any]:
        """The shares the student created on Kovan."""
        return self.kovan.list_shares()

    def _kovan_file(self, path: str) -> dict[str, Any]:
        entry = self.kovan.stat(path)
        if entry is None:
            raise KovanError(f"Not found on Kovan: {normalize_path(path)}")
        if entry["type"] != "file":
            raise KovanError(f"{entry['path']} is a folder; use kovan_browse(mode='list').")
        return entry

    def kovan_read_file(self, path: str, max_chars: int = 20000) -> dict[str, Any]:
        """Return the text of one Kovan file (PDF, DOCX, PPTX, text)."""
        max_chars = max(1_000, min(int(max_chars), 200_000))
        entry = self._kovan_file(path)
        if (entry.get("size") or 0) > MAX_EXTRACT_BYTES:
            raise KovanError(f"The file is larger than the {MAX_EXTRACT_BYTES // (1024 * 1024)} MiB reading limit.")
        data = self.kovan.read_bytes(entry["path"], MAX_EXTRACT_BYTES)
        extension = Path(entry["name"]).suffix.lower()
        result = extract_text_from_bytes(data, extension=extension, max_chars=max_chars)
        result.update({
            "path": entry["path"], "name": entry["name"], "size_bytes": len(data),
            "modified": entry.get("modified"), "untrusted_external_content": True,
        })
        return result

    def kovan_download(self, path: str) -> dict[str, Any]:
        """Save one Kovan file under the downloads folder (downloads/kovan)."""
        max_bytes = max_download_bytes()
        try:
            target_dir = resolve_output_dir(None, state_dir=self.state_dir,
                                            default=downloads_dir(self.state_dir) / "kovan")
        except LocalFileError as exc:
            raise KovanError(str(exc)) from exc
        entry = self._kovan_file(path)
        if (entry.get("size") or 0) > max_bytes:
            raise KovanError(f"The file is larger than the {max_bytes // (1024 * 1024)} MiB download limit.")
        try:
            name, neutralised = safe_download_name(entry["name"])
        except LocalFileError as exc:
            raise KovanError(str(exc)) from exc
        response = self.kovan.open_file(entry["path"])
        try:
            target, handle = create_new_file(target_dir, name)
            written = 0
            try:
                with handle:
                    for chunk in response.iter_content(chunk_size=64 * 1024):
                        written += len(chunk)
                        if written > max_bytes:
                            raise KovanError(f"The file is larger than the {max_bytes // (1024 * 1024)} MiB limit.")
                        handle.write(chunk)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
        finally:
            response.close()
        return {
            "remote_path": entry["path"], "local_path": str(target), "size_bytes": written,
            "name_neutralised": neutralised, "modified": entry.get("modified"),
        }

    # -- writes ------------------------------------------------------------

    def kovan_upload(
        self, local_path: str, remote_path: str, overwrite: bool = False,
        confirm: bool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        """Preview, then upload one local file to Kovan."""
        kovan_write.require_writes_enabled()
        plan = kovan_write.plan_upload(
            self.kovan, local_path, remote_path, overwrite=overwrite is True, state_dir=self.state_dir,
        )
        return kovan_write.run(plan, confirm=confirm is True, confirmation_code=confirmation_code)

    def kovan_create_folder(
        self, path: str, confirm: bool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        """Preview, then create one folder on Kovan."""
        kovan_write.require_writes_enabled()
        plan = kovan_write.plan_create_folder(self.kovan, path)
        return kovan_write.run(plan, confirm=confirm is True, confirmation_code=confirmation_code)

    def kovan_move(
        self, source: str, destination: str, confirm: bool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        """Preview, then move or rename a Kovan file or folder."""
        kovan_write.require_writes_enabled()
        plan = kovan_write.plan_move(self.kovan, source, destination)
        return kovan_write.run(plan, confirm=confirm is True, confirmation_code=confirmation_code)

    def kovan_delete(
        self, path: str, confirm: bool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        """Preview, then move a Kovan file or folder to the trash bin."""
        kovan_write.require_writes_enabled()
        plan = kovan_write.plan_delete(self.kovan, path)
        return kovan_write.run(plan, confirm=confirm is True, confirmation_code=confirmation_code)

    def kovan_create_share_link(
        self, path: str, expire_days: int = kovan_write.DEFAULT_EXPIRE_DAYS, password: str | None = None,
        confirm: bool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        """Preview, then create a public read-only link to a Kovan item."""
        kovan_write.require_writes_enabled()
        plan = kovan_write.plan_share_link(self.kovan, path, expire_days=expire_days, password=password)
        return kovan_write.run(plan, confirm=confirm is True, confirmation_code=confirmation_code)
