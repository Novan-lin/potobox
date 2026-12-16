"""PhotoBox Studio Kiosk — Main Flask Backend & Kiosk Launcher."""

from __future__ import annotations

import argparse
import atexit
import base64
import json
import secrets
import socket
import threading
import time
import uuid
import webbrowser
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from flask import Flask, Response, jsonify, request, send_from_directory, session
from PIL import Image

from services import motion, recovery, studio
from services.camera_service import (
    capture_photo,
    check_camera_health,
    get_liveview_jpeg,
    list_available_webcams,
    release_webcam,
    start_digicamcontrol,
)
from services.config_service import (
    CAPTURES_DIR,
    FRAMES_DIR,
    FRONTEND_DIR,
    OUTPUTS_DIR,
    PREVIEWS_DIR,
    SOUNDS_DIR,
    append_session_log,
    archive_old_captures,
    clear_sessions_log,
    delete_session_log,
    ensure_directories,
    load_frames_config,
    load_rfid_data,
    load_sessions_log,
    load_settings,
    save_frames_config,
    save_rfid_data,
    save_settings,
)
from services.device_service import scan_all_devices
from services.gdrive_service import (
    connect_gdrive,
    get_gdrive_status,
    get_session_qr_status,
    start_background_upload,
    start_queue,
)
from services.image_service import (
    VALID_FILTERS, compose_print_image, detect_white_slots, generate_filtered_preview,
)
from services.print_service import check_printer_health, list_printers, print_image
from services.frame_preview import cut_slots, example_frame, preview_4r, validate_slots
from services.voucher_service import (
    available_voucher_codes,
    delete_voucher,
    generate_vouchers,
    get_vouchers_summary,
    validate_and_redeem_voucher,
)

ensure_directories()

app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="")
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.secret_key = secrets.token_bytes(32)
_LAST_OUTPUT_FILE: Path | None = None


@app.after_request
def _disable_ui_cache(response: Response) -> Response:
    if response.mimetype in {"text/html", "application/javascript", "text/css", "application/json"}:
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


def _get_last_output() -> Path | None:
    global _LAST_OUTPUT_FILE
    if _LAST_OUTPUT_FILE and _LAST_OUTPUT_FILE.exists():
        return _LAST_OUTPUT_FILE
    outputs = sorted(OUTPUTS_DIR.glob("*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
    return outputs[0] if outputs else None


@app.route("/")
def serve_kiosk() -> Response:
    session.pop("studio", None)
    return send_from_directory(str(FRONTEND_DIR), "index.html")


@app.route("/admin")
def serve_admin() -> Response:
    return send_from_directory(str(FRONTEND_DIR), "admin.html")


@app.route("/frames/<path:filename>")
def serve_frames(filename: str) -> Response:
    return send_from_directory(str(FRAMES_DIR), filename)


@app.route("/sounds/<path:filename>")
def serve_sounds(filename: str) -> Response:
    return send_from_directory(str(SOUNDS_DIR), filename)


@app.route("/captures/<path:filename>")
def serve_captures(filename: str) -> Response:
    direct = CAPTURES_DIR / filename
    if direct.exists():
        return send_from_directory(str(CAPTURES_DIR), filename)
    # Fallback to dated archive folders
    for folder in sorted(CAPTURES_DIR.iterdir(), reverse=True):
        if folder.is_dir() and (folder / Path(filename).name).exists():
            return send_from_directory(str(folder), Path(filename).name)
    return send_from_directory(str(CAPTURES_DIR), filename)


@app.route("/previews/<path:filename>")
def serve_previews(filename: str) -> Response:
    return send_from_directory(str(PREVIEWS_DIR), filename)


@app.route("/outputs/<path:filename>")
def serve_outputs(filename: str) -> Response:
    return send_from_directory(str(OUTPUTS_DIR), filename)


@app.route("/api/health", methods=["GET"])
def api_health() -> Response:
    settings = load_settings()
    cam = check_camera_health(settings)
    prt = check_printer_health(settings)
    return jsonify({
        "ok": cam["ok"] and prt["ok"],
        "camera": cam,
        "printer": prt,
        "timestamp": datetime.now().isoformat(),
    })


@app.route("/api/config", methods=["GET"])
def api_config() -> Response:
    settings = load_settings()
    frames = load_frames_config()
    public_settings = {
        "app_name": settings["app_name"],
        "branch_tagline": settings["branch_tagline"],
        "branch_name": settings.get("branch_name", "Cabang Utama"),
        "hero_eyebrow": settings.get("hero_eyebrow", "Self-Service Photo Studio"),
        "hero_title": settings.get("hero_title", "Studio Foto Instan dengan Hasil"),
        "hero_highlight": settings.get("hero_highlight", "Cetak 300 DPI."),
        "hero_desc": settings.get("hero_desc", ""),
        "theme": settings["theme"],
        "trigger_mode": settings["trigger_mode"],
        "rfid_validation_mode": settings["rfid_validation_mode"],
        "camera_mode": settings["camera_mode"],
        "webcam_index": settings.get("webcam_index", 0),
        "webcam_resolution": settings["webcam_resolution"],
        "webcam_jpeg_quality": settings["webcam_jpeg_quality"],
        "webcam_label": settings.get("webcam_label", "EOS Webcam Utility"),
        "countdown_seconds": settings["countdown_seconds"],
        "extra_shots": settings["extra_shots"],
        "auto_proceed_seconds": settings["auto_proceed_seconds"],
        "print_reset_seconds": settings["print_reset_seconds"],
        "qr_display_seconds": settings["qr_display_seconds"],
        "default_copies": settings["default_copies"],
        "max_copies": settings["max_copies"],
        "gdrive_enabled": settings.get("gdrive_enabled", True),
        "voucher_required": settings.get("voucher_required", True),
    }
    return jsonify({"settings": public_settings, "frames": frames})


@app.route("/api/trigger/validate", methods=["POST"])
def api_trigger_validate() -> tuple[Response, int] | Response:
    payload: dict[str, Any] = request.get_json(silent=True) or {}
    method = str(payload.get("method", "MANUAL")).upper()
    uid = str(payload.get("uid", "")).strip()
    settings = load_settings()
    trigger_mode = settings.get("trigger_mode", "MANUAL_CLICK")

    if method == "MANUAL" and trigger_mode == "RFID_ONLY":
        return jsonify({"ok": False, "error": "Mode RFID aktif. Silakan tempelkan kartu RFID."}), 403

    if method == "RFID":
        if trigger_mode == "MANUAL_CLICK":
            return jsonify({"ok": False, "error": "Mode Manual aktif. Klik tombol MULAI FOTO."}), 403
        if not uid:
            return jsonify({"ok": False, "error": "UID kartu tidak terbaca."}), 400

        rfid_data = load_rfid_data()
        if settings.get("rfid_validation_mode", "WHITELIST") == "WHITELIST":
            allowed = {c["uid"] for c in rfid_data.get("cards", [])}
            if uid not in allowed:
                return jsonify({"ok": False, "error": f"Kartu {uid} belum terdaftar."}), 403

        rfid_data.setdefault("logs", []).insert(
            0,
            {"uid": uid, "method": "RFID", "timestamp": datetime.now().isoformat()},
        )
        rfid_data["logs"] = rfid_data["logs"][:100]
        save_rfid_data(rfid_data)

    # Opening and cancelling the voucher screen must not discard a paid session.
    if not settings.get("voucher_required", True) or not recovery.current():
        archive_old_captures(int(settings.get("archive_retention_days", 30)))
    session_id = f"SES-{datetime.now().strftime('%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
    if not settings.get("voucher_required", True):
        recovery.record(session_id, begin=True)
    return jsonify({"ok": True, "session_id": session_id, "method": method})


@app.route("/api/voucher/validate", methods=["POST"])
def api_voucher_validate() -> tuple[Response, int] | Response:
    payload: dict[str, Any] = request.get_json(silent=True) or {}
    code = str(payload.get("code", "")).strip()
    session_id = str(payload.get("session_id", "")).strip()
    settings = load_settings()
    result = validate_and_redeem_voucher(code, session_id=session_id, settings=settings)
    if result.get("ok"):
        if recovery.current():
            try:
                archive_old_captures(int(settings.get("archive_retention_days", 30)))
            except OSError:
                app.logger.exception("Arsip ditunda setelah voucher diterima")
        recovery.record(session_id, begin=True)
    return jsonify(result), (200 if result.get("ok") else 403)


@app.route("/api/camera/liveview", methods=["GET"])
def api_camera_liveview() -> Response:
    settings = load_settings()
    try:
        jpeg = get_liveview_jpeg(settings)
        return Response(jpeg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.route("/api/camera/capture", methods=["POST"])
def api_camera_capture() -> tuple[Response, int] | Response:
    payload: dict[str, Any] = request.get_json(silent=True) or {}
    session_id = str(payload.get("session_id") or f"SES-{uuid.uuid4().hex[:6].upper()}")
    shot_index = int(payload.get("shot_index", 1))
    settings = load_settings()
    if session_id == "ADMIN-TEST" and payload.get("dslr_test") is True:
        settings["camera_mode"] = "DIGICAMCONTROL"

    try:
        saved_path = capture_photo(settings, session_id=session_id, shot_index=shot_index)
        info = {}
        if settings["camera_mode"] == "DIGICAMCONTROL":
            with Image.open(saved_path) as photo:
                info = {"camera": str(photo.getexif().get(272, "DSLR USB")),
                        "bytes": saved_path.stat().st_size}
        recovery.record(session_id, shot=(shot_index, saved_path.name))
        return jsonify({
            "ok": True,
            "filename": saved_path.name,
            **info,
            "url": f"/captures/{saved_path.name}",
        })
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/api/camera/upload", methods=["POST"])
def api_camera_upload() -> tuple[Response, int] | Response:
    """Save a captured frame uploaded from browser/WebView2 getUserMedia."""
    file = request.files.get("file")
    if not file:
        return jsonify({"ok": False, "error": "Frame kamera tidak diterima."}), 400

    session_id = str(request.form.get("session_id") or f"SES-{uuid.uuid4().hex[:6].upper()}")
    shot_index = int(request.form.get("shot_index", 1))
    filename = f"{session_id}_shot_{shot_index}_{int(time.time() * 1000)}.jpg"
    out_path = CAPTURES_DIR / filename
    CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
    file.save(out_path)
    recovery.record(session_id, shot=(shot_index, filename))
    return jsonify({"ok": True, "filename": filename, "url": f"/captures/{filename}"})


@app.route("/api/preview/filter", methods=["POST"])
def api_preview_filter() -> tuple[Response, int] | Response:
    payload: dict[str, Any] = request.get_json(silent=True) or {}
    filename = Path(str(payload.get("filename", ""))).name
    filter_name = str(payload.get("filter", "original")).lower()
    if filter_name not in VALID_FILTERS:
        filter_name = "original"

    src = CAPTURES_DIR / filename
    if not src.exists():
        return jsonify({"ok": False, "error": "File foto tidak ditemukan."}), 404

    if filter_name == "original":
        return jsonify({"ok": True, "url": f"/captures/{filename}"})

    prev_name = f"{filter_name}_{filename}"
    prev_path = PREVIEWS_DIR / prev_name
    if not prev_path.exists():
        generate_filtered_preview(src, filter_name, prev_path)

    return jsonify({"ok": True, "url": f"/previews/{prev_name}"})


@app.route("/api/print", methods=["POST"])
def api_print() -> tuple[Response, int] | Response:
    global _LAST_OUTPUT_FILE
    payload: dict[str, Any] = request.get_json(silent=True) or {}
    frame_id = str(payload.get("frame_id", ""))
    photos = payload.get("photos", [])
    filter_name = str(payload.get("filter", "original")).lower()
    copies = int(payload.get("copies", 1))
    session_id = str(payload.get("session_id") or f"SES-{datetime.now().strftime('%H%M%S')}")

    frames = load_frames_config()
    frame_cfg = next((f for f in frames if f["id"] == frame_id), None)
    if not frame_cfg:
        return jsonify({"ok": False, "error": "Template bingkai tidak ditemukan."}), 404

    if not photos:
        return jsonify({"ok": False, "error": "Belum ada foto yang dipilih."}), 400

    photo_paths = [CAPTURES_DIR / Path(str(p)).name for p in photos]
    if not all(p.exists() for p in photo_paths):
        return jsonify({"ok": False, "error": "Sebagian file foto tidak ditemukan."}), 404

    frame_png = FRAMES_DIR / frame_cfg["file"]
    out_filename = f"PRINT_{session_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
    out_path = OUTPUTS_DIR / out_filename

    compose_print_image(frame_cfg, frame_png, photo_paths, filter_name, out_path)
    _LAST_OUTPUT_FILE = out_path

    settings = load_settings()
    print_result = print_image(out_path, settings, copies=copies)

    studio.record_print(print_result, "session")
    recovery.record(session_id, finish=True)
    mode = settings["motion_mode"]
    append_session_log({
        "motion_mode": mode,
        "session_id": session_id,
        "timestamp": datetime.now().isoformat(),
        "trigger_method": str(payload.get("trigger_method", "MANUAL")),
        "frame_id": frame_id,
        "frame_name": frame_cfg.get("name", frame_id),
        "filter": filter_name,
        "copies": copies,
        "raw_photos": [p.name for p in photo_paths],
        "output_file": out_filename,
        "print_status": print_result.get("status", "unknown"),
    })

    motion.start(session_id, photo_paths, out_path, mode, filter_name)
    gdrive_started = False
    if settings.get("gdrive_enabled", True):
        gdrive_started = start_background_upload(
            session_id=session_id,
            branch_name=str(settings.get("branch_name", "Cabang")).replace(" ", "_"),
            root_folder_name=str(settings.get("gdrive_root_folder", "Ombra_PhotoBox_Sessions")),
            output_path=out_path,
            raw_paths=photo_paths,
            frame=frame_cfg if settings["gdrive_high_res"] else None,
            filter_name=filter_name, motion_mode=mode,
        )

    return jsonify({
        "ok": True,
        "output_file": out_filename,
        "output_url": f"/outputs/{out_filename}",
        "print": print_result,
        "gdrive_started": gdrive_started,
    })


@app.route("/api/session/<session_id>/qr", methods=["GET"])
def api_session_qr(session_id: str) -> Response:
    return jsonify({"ok": True, **get_session_qr_status(session_id)})


def _valid_admin_pin(pin: str) -> bool:
    return bool(pin) and pin == str(load_settings().get("admin_pin", "1234"))


@app.get("/api/recovery")
def recovery_status():
    return jsonify(available=bool(recovery.available()))


@app.post("/api/recovery")
def resume_session():
    payload = request.get_json(silent=True) or {}
    if not _valid_admin_pin(str(payload.get("pin", ""))):
        return jsonify(ok=False, error="PIN Admin salah."), 401
    saved = recovery.available()
    if not saved:
        return jsonify(ok=False, error="Sesi sudah berakhir atau foto tidak tersedia."), 404
    return jsonify(ok=True, **saved)


@app.post("/api/session/checkpoint")
def checkpoint():
    payload = request.get_json(silent=True) or {}
    edit = payload.get("edit")
    recovery.record(payload.get("session_id"), finish=payload.get("finish") is True,
                    edit=edit if isinstance(edit, dict) else None)
    return jsonify(ok=True)


@app.route("/api/admin/login", methods=["POST"])
def api_admin_login() -> tuple[Response, int] | Response:
    payload: dict[str, Any] = request.get_json(silent=True) or {}
    pin = str(payload.get("pin", ""))
    if _valid_admin_pin(pin):
        if payload.get("studio") is True:
            session["studio"] = True
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "PIN Admin salah."}), 401


@app.route("/api/admin/studio", methods=["GET", "POST"])
def admin_studio():
    if not session.get("studio"):
        return jsonify(ok=False, error="Masuk kembali ke Studio Admin."), 401
    try:
        if request.method == "POST":
            return jsonify(ok=True, settings=studio.configure(request.get_json(silent=True) or {}))
        return jsonify(ok=True, **studio.report(request.args.get("date")))
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    except Exception:
        app.logger.exception("Pencatatan studio tidak tersedia")
        return jsonify(ok=False, error="Data studio tidak tersedia. Periksa penyimpanan lokal."), 503


@app.route("/api/admin/settings", methods=["GET", "POST"])
def api_admin_settings() -> tuple[Response, int] | Response:
    if request.method == "GET":
        settings = load_settings()
        devices = scan_all_devices(settings)
        dslr_usb = [d for d in devices.get("cameras", {}).get("usb_devices", []) if d.get("class") == "WPD"]
        return jsonify({
            "ok": True,
            "settings": settings,
            "printers": list_printers(),
            "webcams": list_available_webcams(),
            "dslr_devices": dslr_usb,
            "frames": load_frames_config(),
            "gdrive_status": get_gdrive_status(),
            "last_output": _get_last_output().name if _get_last_output() else None,
        })

    payload: dict[str, Any] = request.get_json(silent=True) or {}
    if "qr_display_seconds" in payload:
        seconds = payload["qr_display_seconds"]
        if type(seconds) is not int or not 5 <= seconds <= 300:
            return jsonify(ok=False, error="Durasi QR harus 5–300 detik."), 400
    if payload.get("motion_mode", "off") not in ("off", "gif", "mp4", "both"):
        return jsonify(ok=False, error="Format animasi tidak valid."), 400
    if payload.get("webcam_resolution", "720p") not in ("auto", "720p", "1080p", "2160p"):
        return jsonify({"ok": False, "error": "Resolusi kamera tidak valid"}), 400
    if payload.get("webcam_jpeg_quality", 95) not in (95, 100) or not isinstance(payload.get("gdrive_high_res", False), bool):
        return jsonify({"ok": False, "error": "Pengaturan kualitas tidak valid"}), 400
    release_webcam()
    updated = save_settings(payload)
    return jsonify({"ok": True, "settings": updated})


@app.route("/api/admin/gdrive/status", methods=["GET"])
def api_admin_gdrive_status() -> Response:
    return jsonify({"ok": True, **get_gdrive_status()})


@app.route("/api/admin/gdrive/connect", methods=["POST"])
def api_admin_gdrive_connect() -> tuple[Response, int] | Response:
    res = connect_gdrive()
    return jsonify(res), (200 if res.get("ok") else 400)


@app.route("/api/admin/vouchers", methods=["GET"])
def api_admin_vouchers() -> Response:
    return jsonify({"ok": True, **get_vouchers_summary()})


@app.route("/api/admin/vouchers/generate", methods=["POST"])
def api_admin_vouchers_generate() -> Response:
    payload: dict[str, Any] = request.get_json(silent=True) or {}
    count = max(1, min(500, int(payload.get("count", 100))))
    added = generate_vouchers(count)
    return jsonify({"ok": True, "added_count": len(added), **get_vouchers_summary()})


@app.route("/api/admin/vouchers/<code>", methods=["DELETE"])
def api_admin_vouchers_delete(code: str) -> tuple[Response, int] | Response:
    if not delete_voucher(code):
        return jsonify({"ok": False, "error": "Voucher tidak ditemukan."}), 404
    return jsonify({"ok": True, **get_vouchers_summary()})


@app.route("/api/admin/vouchers/export", methods=["GET", "POST"])
def api_admin_vouchers_export() -> tuple[Response, int] | Response:
    if not session.get("studio"):
        return jsonify(ok=False, error="Masuk kembali ke Studio Admin."), 401
    codes = available_voucher_codes()
    if not codes:
        return jsonify(ok=False, error="Tidak ada voucher tersedia."), 409
    content = "\r\n".join(codes).encode("utf-8")
    filename = "vouchers_tersedia.txt"
    window = app.config.get("NATIVE_WINDOW")
    if request.method == "POST" and window is not None:
        try:
            import webview

            # pywebview 5 uses SAVE_DIALOG, newer versions provide FileDialog.SAVE.
            kind = webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG
            selected = window.create_file_dialog(kind, save_filename=filename, file_types=("Teks (*.txt)",))
            if not selected:
                return jsonify(ok=True, cancelled=True)
            target = Path(selected if isinstance(selected, str) else selected[0])
            if not target.suffix:
                target = target.with_suffix(".txt")
            if target.suffix.lower() != ".txt":
                return jsonify(ok=False, error="Gunakan nama file dengan akhiran .txt."), 400
            target.write_bytes(content)
            return jsonify(ok=True, count=len(codes), filename=target.name)
        except Exception:
            app.logger.exception("Gagal menyimpan TXT voucher")
            return jsonify(ok=False, error="Gagal menyimpan TXT. Coba folder lain."), 500
    return Response(content, mimetype="text/plain", headers={
        "Content-Disposition": f"attachment; filename={filename}",
        "Cache-Control": "no-store",
    })


@app.route("/api/admin/camera/start-digicam", methods=["POST"])
def api_admin_start_digicam() -> tuple[Response, int] | Response:
    settings = load_settings()
    res = start_digicamcontrol(settings)
    return jsonify(res), (200 if res.get("ok") else 404)


@app.route("/api/admin/rfid", methods=["GET", "POST", "DELETE"])
def api_admin_rfid() -> tuple[Response, int] | Response:
    rfid_data = load_rfid_data()
    if request.method == "GET":
        return jsonify({"ok": True, **rfid_data})

    payload: dict[str, Any] = request.get_json(silent=True) or {}
    uid = str(payload.get("uid", "")).strip()
    if not uid:
        return jsonify({"ok": False, "error": "UID wajib diisi."}), 400

    cards = rfid_data.get("cards", [])
    if request.method == "POST":
        if any(c["uid"] == uid for c in cards):
            return jsonify({"ok": False, "error": "Kartu sudah terdaftar."}), 409
        cards.append({
            "uid": uid,
            "label": str(payload.get("label") or f"Kartu {uid[-4:]}"),
            "added_at": datetime.now().isoformat(),
        })
        rfid_data["cards"] = cards
        save_rfid_data(rfid_data)
        return jsonify({"ok": True, "cards": cards})

    rfid_data["cards"] = [c for c in cards if c["uid"] != uid]
    save_rfid_data(rfid_data)
    return jsonify({"ok": True, "cards": rfid_data["cards"]})


@app.route("/api/admin/reprint", methods=["POST"])
def api_admin_reprint() -> tuple[Response, int] | Response:
    payload: dict[str, Any] = request.get_json(silent=True) or {}
    filename = payload.get("output_file")
    target = (OUTPUTS_DIR / Path(str(filename)).name) if filename else _get_last_output()
    if not target or not target.exists():
        return jsonify({"ok": False, "error": "File hasil cetak tidak ditemukan."}), 404
    settings = load_settings()
    result = print_image(target, settings, copies=1)
    studio.record_print(result, "reprint")
    return jsonify({"ok": True, "print": result, "file": target.name})


@app.route("/api/admin/devices", methods=["GET"])
def api_admin_devices() -> Response:
    settings = load_settings()
    return jsonify({"ok": True, **scan_all_devices(settings)})


@app.route("/api/admin/history", methods=["GET"])
def api_admin_history() -> Response:
    return jsonify({"ok": True, "sessions": load_sessions_log()})


@app.delete("/api/admin/history")
def api_admin_clear_history() -> tuple[Response, int] | Response:
    if not session.get("studio"):
        return jsonify(ok=False, error="Masuk kembali ke Studio Admin."), 401
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict) or payload.get("confirm") is not True or not isinstance(payload.get("ids"), list):
        return jsonify(ok=False, error="Konfirmasi penghapusan riwayat diperlukan."), 400
    try:
        count = clear_sessions_log(payload["ids"])
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 409
    except OSError:
        app.logger.exception("Gagal menghapus riwayat")
        return jsonify(ok=False, error="Riwayat tidak dapat disimpan. Coba lagi."), 500
    return jsonify(ok=True, deleted=count)


@app.route("/api/admin/history/<session_id>", methods=["DELETE"])
def api_admin_delete_history(session_id: str) -> tuple[Response, int] | Response:
    removed = delete_session_log(session_id)
    if not removed:
        return jsonify({"ok": False, "error": "Sesi tidak ditemukan."}), 404
    out_file = removed.get("output_file")
    if out_file:
        output = OUTPUTS_DIR / Path(out_file).name
        output.unlink(missing_ok=True)
        for attachment in motion.files_for(output, "both"):
            attachment.unlink(missing_ok=True)
    return jsonify({"ok": True})


@app.route("/api/admin/frames/detect-slots", methods=["POST"])
def api_admin_detect_slots() -> tuple[Response, int] | Response:
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"ok": False, "error": "File wajib dipilih."}), 400
    try:
        width, height, slots = detect_white_slots(file.stream)
        return jsonify({"ok": True, "width": width, "height": height, "slots": slots})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/api/admin/frames", methods=["POST"])
def api_admin_upload_frame() -> tuple[Response, int] | Response:
    file = request.files.get("file")
    name = request.form.get("name", "Custom Frame").strip() or "Custom Frame"
    layout = request.form.get("layout", "Custom Frame (300 DPI)").strip()
    slots_raw = request.form.get("slots", "").strip()
    auto_cutout = request.form.get("auto_cutout", "true").lower() == "true"

    if not file or not file.filename:
        return jsonify({"ok": False, "error": "File bingkai wajib dipilih."}), 400

    orig_stem = Path(file.filename).stem
    safe_name = f"{orig_stem}.png"
    target = FRAMES_DIR / safe_name

    with Image.open(file.stream) as uploaded:
        rgba = uploaded.convert("RGBA")
        width, height = rgba.size

        parsed_slots: list[dict[str, int]] = []
        if slots_raw:
            try:
                candidate = json.loads(slots_raw)
                if isinstance(candidate, list) and candidate:
                    parsed_slots = [
                        {
                            "x": int(s["x"]),
                            "y": int(s["y"]),
                            "w": int(s["w"]),
                            "h": int(s["h"]),
                        }
                        for s in candidate
                    ]
            except Exception:
                return jsonify({"ok": False, "error": "Format koordinat slot tidak valid."}), 400

        if not parsed_slots:
            parsed_slots = [
                {"x": int(width * 0.08), "y": int(height * 0.08), "w": int(width * 0.84), "h": int(height * 0.24)},
                {"x": int(width * 0.08), "y": int(height * 0.35), "w": int(width * 0.84), "h": int(height * 0.24)},
                {"x": int(width * 0.08), "y": int(height * 0.62), "w": int(width * 0.84), "h": int(height * 0.24)},
            ]

        try:
            validate_slots(rgba, parsed_slots)
        except ValueError:
            return jsonify(ok=False, error="Periksa ukuran dan posisi slot di dalam bingkai."), 400

        if auto_cutout:
            cut_slots(rgba, parsed_slots)

        rgba.save(target, "PNG", dpi=(300, 300))

    frames = load_frames_config()
    fid = orig_stem
    new_entry = {
        "id": fid,
        "name": name,
        "file": safe_name,
        "layout": layout,
        "width": width,
        "height": height,
        "slot_count": len(parsed_slots),
        "slots": parsed_slots,
    }
    frames = [f for f in frames if f["id"] != fid]
    frames.append(new_entry)
    save_frames_config(frames)
    return jsonify({"ok": True, "frame": new_entry, "frames": frames})


@app.patch("/api/admin/frames/<frame_id>")
def rename_frame(frame_id: str) -> tuple[Response, int] | Response:
    data = request.get_json(silent=True)
    name = data.get("name") if isinstance(data, dict) else None
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        return jsonify(ok=False, error="Nama bingkai harus 1–80 karakter."), 400
    frames = load_frames_config()
    frame = next((item for item in frames if item["id"] == frame_id), None)
    if not frame:
        return jsonify(ok=False, error="Bingkai tidak ditemukan."), 404
    frame["name"] = name.strip()
    save_frames_config(frames)
    return jsonify(ok=True, frames=frames)


@app.post("/api/admin/frames/preview")
@app.post("/api/admin/frames/test-print")
def preview_or_test_frame() -> tuple[Response, int] | Response:
    """Use sample poses for a draft upload or an existing frame. Never create a customer session."""
    frame_id = request.form.get("frame_id")
    try:
        if frame_id:
            frame = next((f for f in load_frames_config() if f["id"] == frame_id), None)
            if not frame:
                return jsonify(ok=False, error="Bingkai tidak ditemukan."), 404
            source = FRAMES_DIR / frame["file"]
            slots = frame["slots"]
            cutout = False
        else:
            file = request.files.get("file")
            if not file:
                return jsonify(ok=False, error="Pilih file bingkai."), 400
            source = file.stream
            slots = json.loads(request.form.get("slots", "[]"))
            cutout = request.form.get("auto_cutout") == "true"
        with Image.open(source) as img:
            if frame_id and img.size != (frame["width"], frame["height"]):
                img = img.convert("RGBA").resize((frame["width"], frame["height"]), Image.Resampling.LANCZOS)
            sample = example_frame(img, slots, cutout)
    except (OSError, TypeError, ValueError, KeyError, OverflowError, Image.DecompressionBombError):
        return jsonify(ok=False, error="Periksa file dan koordinat slot. Semua slot harus berada di dalam bingkai."), 400

    if request.path.endswith("/preview"):
        jpeg, details = preview_4r(sample)
        return jsonify(ok=True, image=base64.b64encode(jpeg).decode("ascii"), **details)

    if request.form.get("confirm") != "true":
        return jsonify(ok=False, error="Konfirmasi tes cetak terlebih dahulu."), 400
    try:
        with TemporaryDirectory() as temp:
            path = Path(temp) / "Tes-Bingkai-4R.jpg"
            sample.save(path, "JPEG", quality=96, dpi=(300, 300))
            result = print_image(path, load_settings(), copies=1)
            studio.record_print(result, "test")
            return jsonify(ok=True, status=result["status"])
    except Exception:
        app.logger.exception("Tes cetak 4R gagal")
        return jsonify(ok=False, error="Tes cetak gagal. Periksa printer dan pengaturan kertas."), 500


@app.route("/api/admin/frames/<frame_id>", methods=["DELETE"])
def api_admin_delete_frame(frame_id: str) -> tuple[Response, int] | Response:
    frames = load_frames_config()
    remaining = [f for f in frames if f["id"] != frame_id]
    if len(remaining) == len(frames):
        return jsonify({"ok": False, "error": "Bingkai tidak ditemukan."}), 404
    save_frames_config(remaining)
    return jsonify({"ok": True, "frames": remaining})


def _find_free_port(host: str, preferred: int = 5055) -> int:
    """Return preferred port if available, otherwise an OS-assigned free port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sock.connect_ex((host, preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def _wait_for_server(url: str, timeout: float = 8.0) -> None:
    """Wait until Flask responds on /api/health before opening the UI window."""
    import urllib.request

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=0.5) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.15)


def main() -> None:
    parser = argparse.ArgumentParser(description="PhotoBox Studio Kiosk")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="Port server (0 = otomatis cari port kosong)")
    parser.add_argument("--desktop", action="store_true", help="Buka jendela aplikasi desktop (default)")
    parser.add_argument("--kiosk", action="store_true", help="Buka mode kiosk fullscreen")
    parser.add_argument("--browser", action="store_true", help="Buka di browser standar")
    parser.add_argument("--no-browser", action="store_true", help="Jalankan server saja tanpa membuka UI")
    args = parser.parse_args()
    start_queue()

    port = args.port if args.port > 0 else _find_free_port(args.host, preferred=5055)
    url = f"http://{args.host}:{port}"

    use_native_window = args.kiosk or args.desktop or (not args.browser and not args.no_browser)

    if use_native_window:
        try:
            import webview  # type: ignore

            t = threading.Thread(
                target=lambda: app.run(host=args.host, port=port, debug=False, use_reloader=False),
                daemon=True,
            )
            t.start()
            _wait_for_server(url)
            atexit.register(release_webcam)
            win = webview.create_window(
                "PhotoBox Studio Kiosk — Bright Green Edition",
                url,
                width=1280,
                height=820,
                maximized=not args.kiosk,
                fullscreen=args.kiosk,
            )

            # Only the native window can request shutdown. Never expose an HTTP shutdown route.
            def exit_app(pin: str) -> bool:
                if not _valid_admin_pin(pin):
                    return False
                win.destroy()
                return True

            win.expose(exit_app)
            win.events.closed += release_webcam
            app.config["NATIVE_WINDOW"] = win
            try:
                webview.start(private_mode=False)
            finally:
                app.config.pop("NATIVE_WINDOW", None)
            release_webcam()
            return
        except ImportError:
            print("pywebview belum terpasang, beralih ke mode browser...")

    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    app.run(host=args.host, port=port, debug=False)


if __name__ == "__main__":
    main()
