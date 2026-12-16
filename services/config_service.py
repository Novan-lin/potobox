"""Configuration, path resolution, and daily archive management."""

from __future__ import annotations

import json
import shutil
import sys
import threading
from tempfile import NamedTemporaryFile
from functools import wraps
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


def get_base_dir() -> Path:
    """Resolve project root reliably in both dev and PyInstaller --onedir builds."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = get_base_dir()
CONFIG_DIR = BASE_DIR / "config"
ASSETS_DIR = BASE_DIR / "assets"
FRAMES_DIR = ASSETS_DIR / "frames"
SOUNDS_DIR = ASSETS_DIR / "sounds"
STORAGE_DIR = BASE_DIR / "storage"
CAPTURES_DIR = STORAGE_DIR / "captures"
OUTPUTS_DIR = STORAGE_DIR / "outputs"
PREVIEWS_DIR = STORAGE_DIR / "previews"
FRONTEND_DIR = BASE_DIR / "frontend"

SETTINGS_PATH = CONFIG_DIR / "settings.json"
FRAMES_CONFIG_PATH = CONFIG_DIR / "frames_config.json"
RFID_CARDS_PATH = CONFIG_DIR / "rfid_cards.json"
SESSIONS_LOG_PATH = CONFIG_DIR / "sessions_log.json"


def ensure_directories() -> None:
    """Create required runtime directories if missing."""
    for d in (CONFIG_DIR, FRAMES_DIR, SOUNDS_DIR, CAPTURES_DIR, OUTPUTS_DIR, PREVIEWS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def load_settings() -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "app_name": "PhotoBox Studio",
        "branch_name": "Cabang Utama",
        "branch_tagline": "300 DPI Offline",
        "hero_eyebrow": "Self-Service Photo Studio",
        "hero_title": "Studio Foto Instan dengan Hasil",
        "hero_highlight": "Cetak 300 DPI.",
        "hero_desc": "Pilih bingkai favorit, ambil beberapa pose terbaik di depan kamera, dan bawa pulang cetakan foto berkualitas studio dalam hitungan detik.",
        "theme": "bright_green",
        "trigger_mode": "MANUAL_CLICK",
        "rfid_validation_mode": "WHITELIST",
        "camera_mode": "WEBCAM",
        "webcam_index": 0,
        "webcam_resolution": "720p",
        "webcam_jpeg_quality": 95,
        "gdrive_high_res": False,
        "digicam_url": "http://127.0.0.1:5513",
        "countdown_seconds": 8,
        "extra_shots": 2,
        "auto_proceed_seconds": 120,
        "print_reset_seconds": 8,
        "motion_mode": "both",
        "printer_name": "SIMULATION",
        "print_simulation": True,
        "default_copies": 1,
        "max_copies": 2,
        "admin_pin": "1234",
        "archive_retention_days": 30,
        "gdrive_enabled": True,
        "gdrive_root_folder": "Ombra_PhotoBox_Sessions",
        "voucher_required": True,
        "universal_voucher_code": "ombra#123",
    }
    data = _read_json(SETTINGS_PATH, {})
    settings = {**defaults, **data}
    seconds = settings.get("qr_display_seconds", settings["print_reset_seconds"])
    settings["qr_display_seconds"] = max(5, min(300, seconds)) if type(seconds) is int else 20
    return settings


def save_settings(new_settings: dict[str, Any]) -> dict[str, Any]:
    current = load_settings()
    current.update(new_settings)
    _write_json(SETTINGS_PATH, current)
    return current


def load_frames_config() -> list[dict[str, Any]]:
    data = _read_json(FRAMES_CONFIG_PATH, {"frames": []})
    return data.get("frames", [])


def save_frames_config(frames: list[dict[str, Any]]) -> None:
    _write_json(FRAMES_CONFIG_PATH, {"frames": frames})


def load_rfid_data() -> dict[str, Any]:
    return _read_json(RFID_CARDS_PATH, {"cards": [], "logs": []})


def save_rfid_data(data: dict[str, Any]) -> None:
    _write_json(RFID_CARDS_PATH, data)


def atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    try:
        with tmp:
            json.dump(data, tmp, indent=2, ensure_ascii=False)
        Path(tmp.name).replace(path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


_log_lock = threading.RLock()


def _locked_log(fn):
    @wraps(fn)
    def locked(*args, **kwargs):
        with _log_lock:
            return fn(*args, **kwargs)
    return locked


@_locked_log
def load_sessions_log() -> list[dict[str, Any]]:
    data = _read_json(SESSIONS_LOG_PATH, {"sessions": []})
    return data.get("sessions", [])


@_locked_log
def append_session_log(entry: dict[str, Any]) -> None:
    sessions = load_sessions_log()
    sessions.insert(0, entry)
    atomic_json(SESSIONS_LOG_PATH, {"sessions": sessions[:200]})


@_locked_log
def update_session_log(session_id: str, patch: dict[str, Any]) -> None:
    sessions = load_sessions_log()
    updated = False
    for s in sessions:
        if s.get("session_id") == session_id:
            s.update(patch)
            updated = True
            break
    if updated:
        atomic_json(SESSIONS_LOG_PATH, {"sessions": sessions})


@_locked_log
def clear_sessions_log(expected_ids: list[str]) -> int:
    """Clear only the confirmed list. Preserve files and pending Drive jobs."""
    sessions = load_sessions_log()
    if [item["session_id"] for item in sessions] != expected_ids:
        raise ValueError("Riwayat berubah. Periksa daftar terbaru dan konfirmasi lagi.")
    if sessions:
        atomic_json(SESSIONS_LOG_PATH, {"sessions": []})
    return len(sessions)


@_locked_log
def delete_session_log(session_id: str) -> dict[str, Any] | None:
    sessions = load_sessions_log()
    removed = next((s for s in sessions if s.get("session_id") == session_id), None)
    if removed is not None:
        remaining = [s for s in sessions if s.get("session_id") != session_id]
        atomic_json(SESSIONS_LOG_PATH, {"sessions": remaining})
    return removed


def archive_old_captures(retention_days: int = 30) -> None:
    """Move loose capture files into dated folders and purge expired archives."""
    ensure_directories()
    today_folder = CAPTURES_DIR / datetime.now().strftime("%Y-%m-%d")
    for item in CAPTURES_DIR.iterdir():
        if item.is_file() and item.suffix.lower() in {".jpg", ".jpeg", ".png"}:
            today_folder.mkdir(parents=True, exist_ok=True)
            target = today_folder / item.name
            if not target.exists():
                try:
                    shutil.move(str(item), str(target))
                except PermissionError:
                    # Windows can briefly lock a photo during a background upload.
                    # Leave it in place and retry on the next archive pass.
                    continue

    # Clean previews folder on new session
    for prev in PREVIEWS_DIR.iterdir():
        if prev.is_file():
            prev.unlink(missing_ok=True)

    # Purge old dated archive folders
    cutoff = datetime.now() - timedelta(days=max(1, retention_days))
    for folder in CAPTURES_DIR.iterdir():
        if folder.is_dir():
            try:
                folder_date = datetime.strptime(folder.name, "%Y-%m-%d")
                if folder_date < cutoff:
                    shutil.rmtree(folder, ignore_errors=True)
            except ValueError:
                continue
