"""Changing files on İTÜ Kovan: upload, new folder, move, delete, public link.

On by default, like writing mail; ``NINOVA_KOVAN_WRITES=0`` switches all of
it off. The model filling in these arguments also reads files and mail
written by others, so every write is a two-step call:

1. without ``confirm`` it only reads, and returns a preview with a
   ``confirmation_code`` computed from exactly what would be done,
2. with ``confirm=true`` and that code it asks the user in the client's own
   dialog when the client has one, then sends the request once.

A write is never retried. When the connection breaks during one, the result
says ``uncertain`` and that it must not be repeated blindly. A public link
password is never logged or returned.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .interaction import _clean, confirm_write, public_confirmation
from .kovan_client import KovanClient, KovanError, KovanTransportError, normalize_path
from .local_files import DANGEROUS_EXTENSIONS, LocalFileError, downloads_dir, resolve_downloads_file
from .operator_settings import env_flag

WRITES_ENV = "NINOVA_KOVAN_WRITES"
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
DEFAULT_EXPIRE_DAYS = 7
MAX_EXPIRE_DAYS = 90
_SECRET_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".kdbx", ".ppk", ".env"}


def require_writes_enabled() -> None:
    if not env_flag(WRITES_ENV, default=True):
        raise KovanError(
            f"Changing Kovan files is switched off by the operator ({WRITES_ENV}=0). Nothing was changed."
        )


@dataclass
class Plan:
    """One write: what the preview shows, what the dialog asks and what is sent."""

    action: str
    preview: dict[str, Any]
    dialog: list[str]
    perform: Callable[[], dict[str, Any]]
    # Parts of the code that must not show in the preview (file hash, password hash).
    secret_parts: list[str] = field(default_factory=list)

    def code(self) -> str:
        digest = hashlib.sha256()
        parts = [self.action, *(f"{key}={self.preview[key]!r}" for key in sorted(self.preview)), *self.secret_parts]
        for part in parts:
            raw = part.encode("utf-8", errors="surrogatepass")
            digest.update(len(raw).to_bytes(8, "big") + raw)
        return digest.hexdigest()[:12]


def run(plan: Plan, *, confirm: bool, confirmation_code: str | None) -> dict[str, Any]:
    code = plan.code()
    preview = {"action": plan.action, "done": False, **plan.preview, "confirmation_code": code}
    if confirm is not True:
        return {**preview, "ok": True, "dry_run": True, "message": (
            "Preview only, nothing was changed on Kovan. Show the user this preview. After they approve, call "
            "again with the same arguments, confirm=true and this confirmation_code.")}
    if str(confirmation_code or "").strip() != code:
        return {**preview, "ok": False, "status": "confirmation_code_mismatch", "message": (
            "Nothing was changed. The code is missing or belongs to a different request. Show this preview to "
            "the user and use its code only after they approve it.")}
    lines = ["İTÜ MCP, Kovan'daki dosyalarınızı DEĞİŞTİRMEK üzere.", "", *plan.dialog, "", "Onaylıyor musunuz?"]
    confirmation = confirm_write("\n".join(lines))
    if confirmation is not None and confirmation["proceed"] is not True:
        return {**preview, "ok": False, "status": confirmation["status"], "message": confirmation["note"],
                "confirmation": public_confirmation(confirmation)}
    extra = {"confirmation": public_confirmation(confirmation)} if confirmation is not None else {}
    try:
        outcome = plan.perform()
    except KovanTransportError:
        return {**preview, **extra, "ok": False, "done": None, "status": "uncertain", "message": (
            "The connection broke during the request, so it is unknown whether Kovan made the change. Do not "
            "repeat it before the user has checked in the Kovan web page.")}
    return {**preview, **extra, "done": True, "status": "done", "ok": True, **outcome}


def _status_error(response: Any, what: str, known: dict[int, str] | None = None) -> KovanError:
    status = response.status_code
    response.close()
    message = (known or {}).get(status) or f"Kovan answered HTTP {status}."
    return KovanError(f"{what}: {message} Nothing was changed.")


def _require_existing(client: KovanClient, path: str, what: str) -> dict[str, Any]:
    entry = client.stat(path)
    if entry is None:
        raise KovanError(f"{what} not found on Kovan: {path}")
    return entry


def _describe(entry: dict[str, Any]) -> str:
    if entry["type"] == "folder":
        return f"klasör ({entry.get('size') or 0} bayt içerik)"
    return f"dosya ({entry.get('size') or 0} bayt)"


# -- upload -----------------------------------------------------------------


def read_local_upload(raw: str, state_dir: Path) -> tuple[Path, bytes]:
    """The local file to upload; only files in the downloads directory qualify.

    An upload followed by a public link would publish any file the model can
    name, and a client without a dialog cannot show the user the path. So the
    user has to put the file in the downloads directory first.
    """
    try:
        path = resolve_downloads_file(raw, state_dir=state_dir, what="local_path")
    except LocalFileError as exc:
        raise KovanError(str(exc)) from exc
    downloads = downloads_dir(state_dir).resolve()
    visible = path.relative_to(downloads)
    suffix = path.suffix.lower()
    if any(part.startswith(".") for part in visible.parts) or suffix in _SECRET_SUFFIXES:
        raise KovanError("Hidden files and key files cannot be uploaded to Kovan.")
    if suffix in DANGEROUS_EXTENSIONS:
        raise KovanError(f"Files of type {suffix} cannot be uploaded to Kovan.")
    if not path.is_file():
        raise KovanError(f"Local file not found: {path.name}")
    if path.stat().st_size > MAX_UPLOAD_BYTES:
        raise KovanError(f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB.")
    return path, path.read_bytes()


def plan_upload(
    client: KovanClient, local_path: str, remote_path: str, *, overwrite: bool, state_dir: Path,
) -> Plan:
    path, data = read_local_upload(local_path, state_dir)
    target = normalize_path(remote_path, what="remote_path")
    if target == "/" or str(remote_path).rstrip().endswith("/"):
        # A folder was named: the file keeps its own name inside it.
        target = normalize_path(f"{target}/{path.name}", what="remote_path")
    existing = client.stat(target)
    if existing is not None and existing["type"] == "folder":
        target = normalize_path(f"{target}/{path.name}", what="remote_path")
        existing = client.stat(target)
    if existing is not None and existing["type"] == "folder":
        raise KovanError(f"{target} is a folder on Kovan.")
    if existing is not None and not overwrite:
        raise KovanError(f"{target} already exists on Kovan. Pass overwrite=true to replace it. Nothing was changed.")
    parent = target.rsplit("/", 1)[0] or "/"
    if parent != "/" and (client.stat(parent) or {}).get("type") != "folder":
        raise KovanError(f"The folder {parent} does not exist on Kovan. Create it first.")
    sha = hashlib.sha256(data).hexdigest()

    def perform() -> dict[str, Any]:
        response = client.upload(target, data, overwrite=overwrite)
        if response.status_code not in (200, 201, 204):
            raise _status_error(response, "Upload refused", {
                412: "the file appeared on Kovan in the meantime.",
                507: "the Kovan quota is full.",
                409: "the parent folder does not exist.",
                403: "Kovan does not allow this file or folder.",
            })
        response.close()
        return {"message": "Kovan stored the file.", "etag": (response.headers.get("ETag") or "").strip('"') or None}

    dialog = [
        f"Yüklenecek yerel dosya: {_clean(path, 260)} ({len(data)} bayt)",
        f"Kovan'daki hedef: {_clean(target, 260)}",
    ]
    if existing is not None:
        dialog.append(f"DİKKAT: Kovan'daki mevcut dosya ({existing.get('size') or 0} bayt) DEĞİŞTİRİLECEK.")
    return Plan(
        action="upload",
        preview={
            "local_path": str(path), "remote_path": target, "size_bytes": len(data),
            "replaces_existing": existing is not None, "overwrite": overwrite,
        },
        dialog=dialog, perform=perform, secret_parts=[sha],
    )


# -- folder, move, delete -----------------------------------------------------


def plan_create_folder(client: KovanClient, path: str) -> Plan:
    target = normalize_path(path)
    if target == "/":
        raise KovanError("path must name the new folder.")
    if client.stat(target) is not None:
        raise KovanError(f"{target} already exists on Kovan. Nothing was changed.")
    parent = target.rsplit("/", 1)[0] or "/"
    if parent != "/" and (client.stat(parent) or {}).get("type") != "folder":
        raise KovanError(f"The folder {parent} does not exist on Kovan. Create it first.")

    def perform() -> dict[str, Any]:
        response = client.create_folder(target)
        if response.status_code != 201:
            raise _status_error(response, "Folder not created", {405: "it already exists.", 409: "the parent is missing."})
        response.close()
        return {"message": "Kovan created the folder."}

    return Plan(action="create_folder", preview={"path": target},
                dialog=[f"Oluşturulacak klasör: {_clean(target, 260)}"], perform=perform)


def plan_move(client: KovanClient, source: str, destination: str) -> Plan:
    src = normalize_path(source, what="source")
    dst = normalize_path(destination, what="destination")
    if "/" in (src, dst):
        raise KovanError("The Kovan root folder cannot be moved or replaced.")
    entry = _require_existing(client, src, "source")
    target = client.stat(dst)
    if target is not None and target["type"] == "folder":
        dst = normalize_path(f"{dst}/{entry['name']}", what="destination")
        target = client.stat(dst)
    if target is not None:
        raise KovanError(f"{dst} already exists on Kovan; nothing is replaced by a move. Nothing was changed.")
    if dst == src or dst.startswith(src + "/"):
        raise KovanError("A folder cannot be moved into itself.")
    parent = dst.rsplit("/", 1)[0] or "/"
    if parent != "/" and (client.stat(parent) or {}).get("type") != "folder":
        raise KovanError(f"The folder {parent} does not exist on Kovan. Create it first.")

    def perform() -> dict[str, Any]:
        response = client.move(src, dst)
        if response.status_code not in (201, 204):
            raise _status_error(response, "Move refused", {
                412: "the destination exists.", 409: "the destination folder is missing.",
                403: "Kovan does not allow this move.",
            })
        response.close()
        return {"message": "Kovan moved the item."}

    return Plan(
        action="move", preview={"source": src, "destination": dst, "type": entry["type"], "size": entry.get("size")},
        dialog=[f"Taşınacak: {_clean(src, 260)} ({_describe(entry)})", f"Yeni yer: {_clean(dst, 260)}"],
        perform=perform,
    )


def plan_delete(client: KovanClient, path: str) -> Plan:
    target = normalize_path(path)
    if target == "/":
        raise KovanError("The Kovan root folder cannot be deleted.")
    entry = _require_existing(client, target, "path")

    def perform() -> dict[str, Any]:
        response = client.delete(target)
        if response.status_code not in (200, 204):
            raise _status_error(response, "Delete refused", {404: "it is already gone.", 403: "Kovan does not allow it."})
        response.close()
        return {"message": (
            "Kovan moved the item to its trash bin (Silinen dosyalar). It can be restored from the Kovan web page "
            "until the trash bin is emptied or its retention runs out.")}

    return Plan(
        action="delete",
        preview={"path": target, "type": entry["type"], "size": entry.get("size"), "goes_to": "trash_bin"},
        dialog=[f"Silinecek: {_clean(target, 260)} ({_describe(entry)})",
                "Öğe Kovan'ın çöp kutusuna (Silinen dosyalar) taşınır; oradan geri alınabilir."],
        perform=perform,
    )


# -- public link ----------------------------------------------------------------


def plan_share_link(
    client: KovanClient, path: str, *, expire_days: int = DEFAULT_EXPIRE_DAYS,
    password: str | None = None, today: date | None = None,
) -> Plan:
    target = normalize_path(path)
    if target == "/":
        raise KovanError("The whole Kovan root cannot be shared by link.")
    try:
        days = int(expire_days)
    except (TypeError, ValueError) as exc:
        raise KovanError("expire_days must be a whole number of days.") from exc
    if not 1 <= days <= MAX_EXPIRE_DAYS:
        raise KovanError(f"expire_days must be between 1 and {MAX_EXPIRE_DAYS}.")
    if password is not None and (len(password) < 8 or len(password) > 200):
        raise KovanError("A link password needs 8 to 200 characters.")
    entry = _require_existing(client, target, "path")
    expire_date = ((today or date.today()) + timedelta(days=days)).isoformat()
    secret = [hashlib.sha256(password.encode("utf-8")).hexdigest()] if password else []

    def perform() -> dict[str, Any]:
        share = client.create_public_link(target, expire_date=expire_date, password=password)
        return {"share": share, "url": share.get("url"), "message": (
            "Kovan created the public link. Anyone who has the link can open the item until it expires.")}

    return Plan(
        action="create_share_link",
        preview={
            "path": target, "type": entry["type"], "expire_date": expire_date, "password_protected": bool(password),
            "permissions": "read_only", "warning": (
                "Anyone who has the link can open and download this item until the expiry date"
                + ("" if password else ", without a password") + "."),
        },
        dialog=[
            f"Herkese açık bağlantı oluşturulacak: {_clean(target, 260)} ({_describe(entry)})",
            f"Son geçerlilik tarihi: {expire_date}",
            "DİKKAT: Bağlantıya sahip OLAN HERKES bu öğeyi açıp indirebilir"
            + (" (parola korumalı)." if password else "; parola yok."),
        ],
        perform=perform, secret_parts=secret,
    )
