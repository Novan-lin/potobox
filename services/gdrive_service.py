"""Google Drive upload & QR Code generation service."""

from __future__ import annotations

import logging
import json
import time
from functools import partial
import threading
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any, Optional

import qrcode

from services import motion
from services.config_service import (
    CAPTURES_DIR, CONFIG_DIR, FRAMES_DIR, OUTPUTS_DIR, STORAGE_DIR,
    atomic_json, load_settings, update_session_log,
)
from services.image_service import render_drive_image

CREDENTIALS_PATH = CONFIG_DIR / "credentials.json"
TOKEN_PATH = CONFIG_DIR / "token.json"
SCOPES = ["https://www.googleapis.com/auth/drive.file"]

DriveRenderer = Callable[[], Optional[tuple[BytesIO, tuple[int, int]]]]

_SESSION_QR_CACHE: dict[str, dict[str, Any]] = {}


def _load_credentials() -> Any:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not TOKEN_PATH.exists():
        return None

    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    return creds if creds and creds.valid else None


def get_gdrive_status() -> dict[str, Any]:
    has_creds_file = CREDENTIALS_PATH.exists()
    connected = False
    message = "credentials.json belum ada"
    if has_creds_file:
        try:
            creds = _load_credentials()
            if creds:
                connected = True
                message = "Terhubung ke Google Drive"
            else:
                message = "Belum login (klik Hubungkan Google Drive)"
        except Exception as exc:
            message = f"Token perlu login ulang: {exc}"
    return {
        "has_credentials": has_creds_file,
        "connected": connected,
        "message": message,
    }


def connect_gdrive() -> dict[str, Any]:
    """Run one-time OAuth 2.0 browser flow to generate config/token.json."""
    if not CREDENTIALS_PATH.exists():
        return {"ok": False, "error": "File config/credentials.json tidak ditemukan."}

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    return {"ok": True, "message": "Google Drive berhasil terhubung!"}


def _get_or_create_folder(service: Any, folder_name: str, parent_id: str | None = None) -> str:
    safe_name = folder_name.replace("'", "\\'")
    query = f"name='{safe_name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
    if parent_id:
        query += f" and '{parent_id}' in parents"
    resp = service.files().list(q=query, spaces="drive", fields="files(id, name)", pageSize=1).execute()
    files = resp.get("files", [])
    if files:
        return str(files[0]["id"])

    metadata: dict[str, Any] = {
        "name": folder_name,
        "mimeType": "application/vnd.google-apps.folder",
    }
    if parent_id:
        metadata["parents"] = [parent_id]
    created = service.files().create(body=metadata, fields="id").execute()
    return str(created["id"])


def _generate_qr_png(url: str, out_path: Path) -> None:
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0b2216", back_color="#ffffff")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)


def _upload_worker(
    session_id: str,
    branch_name: str,
    root_folder_name: str,
    output_path: Path,
    raw_paths: list[Path],
    render_digital: DriveRenderer | None = None,
    *, retry=False, motion_mode="off", effect="original",
) -> bool:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload, MediaIoBaseUpload

    try:
        creds = _load_credentials()
        if not creds:
            _SESSION_QR_CACHE[session_id] = {"ready": False, "retrying": True}
            update_session_log(session_id, {"gdrive_status": "not_connected"})
            return False

        service = build("drive", "v3", credentials=creds, cache_discovery=False)
        root_id = _get_or_create_folder(service, root_folder_name or "Ombra_PhotoBox_Sessions")
        sub_name = f"{branch_name}_{session_id}".strip("_")
        sub_id = _get_or_create_folder(service, sub_name, parent_id=root_id)

        seen = set()
        if retry:
            existing = service.files().list(
                q=f"'{sub_id}' in parents and trashed=false", fields="files(name)", pageSize=1000,
            ).execute()
            seen = {f["name"] for f in existing.get("files", [])}

        digital = None
        if output_path.name not in seen:
            # Keep the local print and reprint untouched. A failed render must not block the QR.
            if render_digital:
                try:
                    digital = render_digital()
                except Exception:
                    logging.exception("Render Drive gagal, memakai file cetak")
            if digital:
                media_out = MediaIoBaseUpload(digital[0], mimetype="image/jpeg", resumable=False)
            else:
                media_out = MediaFileUpload(str(output_path), mimetype="image/jpeg", resumable=False)
            service.files().create(
                body={"name": output_path.name, "parents": [sub_id]},
                media_body=media_out,
                fields="id",
            ).execute()

        # A partially completed job may have already shared the folder.
        shared = False
        if retry:
            permissions = service.permissions().list(fileId=sub_id, fields="permissions(type)").execute()
            shared = any(p["type"] == "anyone" for p in permissions.get("permissions", []))
        if not shared:
            service.permissions().create(
                fileId=sub_id,
                body={"type": "anyone", "role": "reader"},
            ).execute()

        folder_meta = service.files().get(fileId=sub_id, fields="webViewLink").execute()
        gdrive_url = str(folder_meta.get("webViewLink", ""))
        if not gdrive_url:
            gdrive_url = f"https://drive.google.com/drive/folders/{sub_id}"

        qr_filename = f"QR_{session_id}.png"
        qr_path = OUTPUTS_DIR / qr_filename
        _generate_qr_png(gdrive_url, qr_path)

        # Prioritize the customer downloads over the original photos. A failed
        # attachment must not hide the QR for a successfully uploaded print.
        uploaded = []
        motion_retry = False
        if motion_mode != "off" and output_path.exists():
            try:
                attachments = motion.ensure(session_id, raw_paths, output_path, motion_mode, effect)
            except Exception:
                logging.exception("Animasi belum tersedia untuk %s", session_id)
                attachments = []
                motion_retry = True
            for attachment in attachments:
                try:
                    if attachment.name not in seen:
                        mime = "image/gif" if attachment.suffix == ".gif" else "video/mp4"
                        service.files().create(
                            body={"name": attachment.name, "parents": [sub_id]},
                            media_body=MediaIoBaseUpload(BytesIO(attachment.read_bytes()),
                                                         mimetype=mime, resumable=False),
                            fields="id",
                        ).execute()
                    uploaded.append(attachment.suffix[1:].upper())
                except Exception:
                    logging.exception("Unggah animasi tertunda untuk %s", session_id)
                    motion_retry = True

        payload = {
            "ready": True,
            "gdrive_url": gdrive_url,
            "qr_url": f"/outputs/{qr_filename}",
            "drive_motion": uploaded,
            "motion_retry": motion_retry,
        }
        _SESSION_QR_CACHE[session_id] = payload
        update_session_log(
            session_id,
            {
                "gdrive_status": "ready",
                "gdrive_url": gdrive_url,
                "qr_file": qr_filename,
                "drive_motion": uploaded,
                **({"drive_size": digital[1]} if digital else {}),
            },
        )

        # Upload remaining raw photos into the same folder
        seen.add(output_path.name)
        for p in raw_paths:
            if p.name not in seen:
                seen.add(p.name)
                media_raw = MediaIoBaseUpload(BytesIO(p.read_bytes()), mimetype="image/jpeg", resumable=False)
                service.files().create(
                    body={"name": p.name, "parents": [sub_id]},
                    media_body=media_raw,
                    fields="id",
                ).execute()
        if motion_retry:
            update_session_log(session_id, {"gdrive_status": "retrying"})
            return False
        return True
    except Exception:
        logging.exception("Upload Drive tertunda untuk %s", session_id)
        if not _SESSION_QR_CACHE.get(session_id, {}).get("ready"):
            _SESSION_QR_CACHE[session_id] = {"ready": False, "retrying": True}
        update_session_log(session_id, {"gdrive_status": "retrying"})
        return False


_QUEUE = STORAGE_DIR / "runtime" / "drive"
_wake = threading.Event()
_worker_lock = threading.Lock()
_worker = None


def start_background_upload(session_id, branch_name, root_folder_name, output_path,
                            raw_paths, frame, filter_name, motion_mode="off"):
    # A missing setup must not cause unrelated sessions to upload on first login.
    if not TOKEN_PATH.is_file() or not CREDENTIALS_PATH.is_file():
        return False
    try:
        stamps = {p.name: p.stat().st_mtime_ns for p in raw_paths}
        if frame:
            stamps["frame"] = (FRAMES_DIR / frame["file"]).stat().st_mtime_ns
    except OSError:
        logging.exception("Berkas Drive tidak tersedia")
        return False
    job = dict(motion_mode=motion_mode, stamps=stamps, session_id=session_id, branch=branch_name, root=root_folder_name,
               output=output_path.name, photos=[p.name for p in raw_paths],
               frame=frame, filter=filter_name, attempts=0, due=0, created=time.time())
    try:
        _SESSION_QR_CACHE[session_id] = {"ready": False, "uploading": True}
        update_session_log(session_id, {"gdrive_status": "queued"})
        atomic_json(_QUEUE / (output_path.stem + ".json"), job)
        start_queue()
        _wake.set()
        return True
    except Exception:
        logging.exception("Antrean Drive gagal disimpan")
        _SESSION_QR_CACHE[session_id] = {"ready": False, "error": "Antrean gagal disimpan"}
        return False


def _find_photo(name, stamp):
    direct = CAPTURES_DIR / Path(name).name
    if direct.is_file() and direct.stat().st_mtime_ns == stamp:
        return direct
    for directory in sorted(CAPTURES_DIR.iterdir(), reverse=True):
        candidate = directory / direct.name
        if directory.is_dir() and candidate.is_file() and candidate.stat().st_mtime_ns == stamp:
            return candidate
    raise FileNotFoundError(name)


def _process(path, settings):
    job = json.loads(path.read_text(encoding="utf-8"))
    sid = job["session_id"]
    output = OUTPUTS_DIR / Path(job["output"]).name
    if not output.is_file() or time.time() - job["created"] > max(1, int(settings["archive_retention_days"])) * 86400:
        path.unlink(missing_ok=True)
        update_session_log(sid, {"gdrive_status": "expired"})
        return
    if job["due"] > time.time():
        return
    try:
        photos = [_find_photo(n, job["stamps"][n]) for n in job["photos"]]
    except FileNotFoundError:
        job["due"] = time.time() + 300
        atomic_json(path, job)
        update_session_log(sid, {"gdrive_status": "missing"})
        return
    frame = job["frame"]
    render = None
    if frame:
        overlay = FRAMES_DIR / frame["file"]
        if overlay.is_file() and overlay.stat().st_mtime_ns == job["stamps"]["frame"]:
            render = partial(render_drive_image, frame, overlay, photos, job["filter"])
    # Mark the attempt before contacting Drive, including crashes after a partial upload.
    job["attempts"] += 1
    job["due"] = time.time() + min(300, 5 * 2 ** min(6, job["attempts"] - 1))
    atomic_json(path, job)
    if _upload_worker(sid, job["branch"], job["root"], output, photos, render,
                      retry=job["attempts"] > 1, motion_mode=job.get("motion_mode", "off"),
                      effect=job["filter"]):
        path.unlink(missing_ok=True)


def _run_queue():
    while True:
        _wake.clear()
        try:
            for path in sorted(_QUEUE.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                settings = load_settings()
                if not settings.get("gdrive_enabled", True):
                    break
                try:
                    _process(path, settings)
                except Exception:
                    logging.exception("Antrean Drive tertunda %s", path.name)
        except Exception:
            logging.exception("Gagal membaca antrean Drive")
        _wake.wait(5)


def start_queue():
    global _worker
    with _worker_lock:
        if not _worker or not _worker.is_alive():
            _worker = threading.Thread(target=_run_queue, daemon=True, name="DriveQueue")
            _worker.start()


def get_session_qr_status(session_id: str) -> dict[str, Any]:
    return _SESSION_QR_CACHE.get(session_id, {"ready": False, "uploading": False})
