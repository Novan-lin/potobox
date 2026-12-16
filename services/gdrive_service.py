"""Google Drive upload & QR Code generation service."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any, Optional

import qrcode

from services.config_service import CONFIG_DIR, OUTPUTS_DIR, update_session_log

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
) -> None:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload, MediaIoBaseUpload

    try:
        creds = _load_credentials()
        if not creds:
            _SESSION_QR_CACHE[session_id] = {"ready": False, "error": "Google Drive belum login"}
            update_session_log(session_id, {"gdrive_status": "not_connected"})
            return

        service = build("drive", "v3", credentials=creds, cache_discovery=False)
        root_id = _get_or_create_folder(service, root_folder_name or "Ombra_PhotoBox_Sessions")
        sub_name = f"{branch_name}_{session_id}".strip("_")
        sub_id = _get_or_create_folder(service, sub_name, parent_id=root_id)

        # Keep the local print and reprint untouched. A failed render must not block the QR.
        digital = None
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

        # Make session subfolder viewable by anyone with the link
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

        payload = {
            "ready": True,
            "gdrive_url": gdrive_url,
            "qr_url": f"/outputs/{qr_filename}",
        }
        _SESSION_QR_CACHE[session_id] = payload
        update_session_log(
            session_id,
            {
                "gdrive_status": "ready",
                "gdrive_url": gdrive_url,
                "qr_file": qr_filename,
                "drive_size": digital[1] if digital else None,
            },
        )

        # Upload remaining raw photos into the same folder
        seen = {output_path.name}
        for p in raw_paths:
            if p.exists() and p.name not in seen:
                seen.add(p.name)
                media_raw = MediaFileUpload(str(p), mimetype="image/jpeg", resumable=False)
                service.files().create(
                    body={"name": p.name, "parents": [sub_id]},
                    media_body=media_raw,
                    fields="id",
                ).execute()
    except Exception as exc:
        _SESSION_QR_CACHE[session_id] = {"ready": False, "error": str(exc)}
        update_session_log(session_id, {"gdrive_status": f"error: {exc}"})


def start_background_upload(
    session_id: str,
    branch_name: str,
    root_folder_name: str,
    output_path: Path,
    raw_paths: list[Path],
    render_digital: DriveRenderer | None = None,
) -> None:
    _SESSION_QR_CACHE[session_id] = {"ready": False, "uploading": True}
    t = threading.Thread(
        target=_upload_worker,
        args=(session_id, branch_name, root_folder_name, output_path, raw_paths, render_digital),
        daemon=True,
    )
    t.start()


def get_session_qr_status(session_id: str) -> dict[str, Any]:
    return _SESSION_QR_CACHE.get(session_id, {"ready": False, "uploading": False})
