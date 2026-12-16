"""Camera service supporting WEBCAM (OpenCV), MOCK studio, and digiCamControl."""

from __future__ import annotations

import io
import math
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFont

from services.config_service import BASE_DIR, CAPTURES_DIR

try:
    import cv2  # type: ignore

    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False

_DSLR_LOCK = threading.Lock()
_WEBCAM_LOCK = threading.Lock()
_WEBCAM_CAP: Any = None
_WEBCAM_INDEX: int | None = None
_LAST_LV_SHOW_TS: float = 0.0
_LV_SHOW_LOCK = threading.Lock()


def _get_webcam(index: int, resolution: str = "720p") -> Any:
    """Open and cache an OpenCV VideoCapture handle for fast live view."""
    global _WEBCAM_CAP, _WEBCAM_INDEX
    if not HAS_CV2:
        raise RuntimeError("opencv-python-headless belum terpasang.")

    if _WEBCAM_CAP is not None and _WEBCAM_INDEX == index and _WEBCAM_CAP.isOpened():
        return _WEBCAM_CAP

    if _WEBCAM_CAP is not None:
        try:
            _WEBCAM_CAP.release()
        except Exception:
            pass
        _WEBCAM_CAP = None

    backend = getattr(cv2, "CAP_DSHOW", 0)
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        cap = cv2.VideoCapture(index)
    if not cap.isOpened():
        raise RuntimeError(f"Kamera index {index} tidak dapat dibuka.")

    # Browser-less fallback. Preserve the existing driver default for legacy sessions.
    if resolution in ("auto", "2160p", "1080p"):
        sizes = [(1920, 1080), (1280, 720)]
        if resolution != "1080p":
            sizes.insert(0, (3840, 2160))
        original = (cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        for width, height in [*sizes, original]:
            try:
                width_set = cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                height_set = cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
                if not (width_set and height_set):
                    continue
                ok, frame = cap.read()
                if ok and frame is not None:
                    break
            except cv2.error:
                continue
    _WEBCAM_CAP = cap
    _WEBCAM_INDEX = index
    return cap


def release_webcam() -> None:
    global _WEBCAM_CAP, _WEBCAM_INDEX
    with _WEBCAM_LOCK:
        if _WEBCAM_CAP is not None:
            try:
                _WEBCAM_CAP.release()
            except Exception:
                pass
            _WEBCAM_CAP = None
            _WEBCAM_INDEX = None


def list_available_webcams(max_index: int = 4) -> list[dict[str, Any]]:
    """Probe available OpenCV camera indices without disrupting active stream."""
    if not HAS_CV2:
        return []

    found: list[dict[str, Any]] = []
    backend = getattr(cv2, "CAP_DSHOW", 0)
    with _WEBCAM_LOCK:
        for idx in range(max_index):
            if _WEBCAM_CAP is not None and _WEBCAM_INDEX == idx and _WEBCAM_CAP.isOpened():
                w = int(_WEBCAM_CAP.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                h = int(_WEBCAM_CAP.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                found.append({"index": idx, "label": f"Kamera #{idx} ({w}x{h})"})
                continue

            cap = cv2.VideoCapture(idx, backend)
            if cap.isOpened():
                w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                found.append({"index": idx, "label": f"Kamera #{idx} ({w}x{h})"})
                cap.release()
    return found


def start_digicamcontrol(settings: dict[str, Any]) -> dict[str, Any]:
    """Launch portable digiCamControl if installed in bin/digiCamControl."""
    import subprocess

    health = check_camera_health({**settings, "camera_mode": "DIGICAMCONTROL"})
    if health["ok"]:
        return {"ok": True, "message": "digiCamControl sudah berjalan di port 5513."}

    candidates = [
        BASE_DIR / "bin" / "digiCamControl" / "CameraControl.exe",
        Path("C:/Program Files (x86)/digiCamControl/CameraControl.exe"),
        Path("C:/Program Files/digiCamControl/CameraControl.exe"),
    ]
    exe = next((p for p in candidates if p.exists()), None)
    if not exe:
        return {"ok": False, "message": "CameraControl.exe tidak ditemukan di bin/digiCamControl/."}

    subprocess.Popen([str(exe)], cwd=str(exe.parent))
    return {"ok": True, "message": "digiCamControl dijalankan. Pastikan Webserver (port 5513) aktif di Settings digiCamControl."}


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def check_camera_health(settings: dict[str, Any]) -> dict[str, Any]:
    mode = settings.get("camera_mode", "MOCK").upper()
    if mode == "MOCK":
        return {"ok": True, "mode": "MOCK", "message": "Kamera Simulasi Aktif"}

    if mode == "WEBCAM":
        # WebRTC/getUserMedia in the frontend owns the camera stream directly
        return {"ok": False, "mode": "WEBCAM", "message": "Verifikasi video di kios"}

    url = settings.get("digicam_url", "http://127.0.0.1:5513").rstrip("/")
    try:
        resp = requests.get(f"{url}/", timeout=1.5)
        if resp.status_code == 200:
            return {"ok": True, "mode": "DIGICAMCONTROL", "message": "digiCamControl Webserver Aktif"}
        return {"ok": False, "mode": "DIGICAMCONTROL", "message": f"digiCamControl HTTP {resp.status_code}"}
    except requests.RequestException:
        return {"ok": False, "mode": "DIGICAMCONTROL", "message": "Webserver digiCamControl (5513) belum aktif"}


def _render_mock_frame(width: int, height: int, pose_label: str, subtitle: str, hue_shift: int = 0) -> Image.Image:
    """Render a bright, realistic studio mock frame with a stylized subject."""
    img = Image.new("RGB", (width, height), (236, 253, 245))
    draw = ImageDraw.Draw(img)

    base_r = (20 + hue_shift * 18) % 80
    base_g = 195 + (hue_shift % 3) * 15
    base_b = 115 + (hue_shift * 20) % 70
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(base_r + (236 - base_r) * t * 0.65)
        g = int(min(255, base_g + (253 - base_g) * t * 0.45))
        b = int(min(255, base_b + (245 - base_b) * t * 0.55))
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    draw.ellipse([int(width * 0.08), int(height * 0.06), int(width * 0.35), int(height * 0.35)], fill=(255, 255, 255))
    draw.ellipse([int(width * 0.7), int(height * 0.12), int(width * 0.94), int(height * 0.4)], fill=(220, 252, 231))

    cx, cy = width // 2, int(height * 0.56)
    head_r = int(min(width, height) * 0.16)
    draw.ellipse(
        [cx - int(head_r * 1.9), cy + int(head_r * 0.55), cx + int(head_r * 1.9), height + int(head_r * 1.4)],
        fill=(21, 128, 61),
    )
    draw.ellipse([cx - head_r, cy - head_r, cx + head_r, cy + head_r], fill=(254, 215, 170), outline=(22, 163, 74), width=4)
    eye_dx = int(head_r * 0.34)
    eye_y = cy - int(head_r * 0.12)
    eye_r = max(4, int(head_r * 0.09))
    draw.ellipse([cx - eye_dx - eye_r, eye_y - eye_r, cx - eye_dx + eye_r, eye_y + eye_r], fill=(20, 83, 45))
    draw.ellipse([cx + eye_dx - eye_r, eye_y - eye_r, cx + eye_dx + eye_r, eye_y + eye_r], fill=(20, 83, 45))
    draw.arc([cx - int(head_r * 0.4), cy - int(head_r * 0.1), cx + int(head_r * 0.4), cy + int(head_r * 0.5)], start=15, end=165, fill=(20, 83, 45), width=5)

    font_lg = _load_font(max(22, width // 24), bold=True)
    font_sm = _load_font(max(16, width // 36), bold=False)
    draw.rounded_rectangle([24, 24, width - 24, 92], radius=18, fill=(255, 255, 255))
    draw.text((44, 58), pose_label, fill=(21, 128, 61), font=font_lg, anchor="lm")
    draw.text((width - 44, 58), subtitle, fill=(22, 163, 74), font=font_sm, anchor="rm")
    return img


def get_liveview_jpeg(settings: dict[str, Any]) -> bytes:
    """Return JPEG bytes for live view stream."""
    mode = settings.get("camera_mode", "MOCK").upper()

    if mode == "WEBCAM":
        idx = int(settings.get("webcam_index", 0))
        with _WEBCAM_LOCK:
            cap = _get_webcam(idx, settings.get("webcam_resolution", "720p"))
            ok, frame = cap.read()
            if not ok or frame is None:
                # Reconnect once if stream dropped
                try:
                    cap.release()
                except Exception:
                    pass
                globals()["_WEBCAM_CAP"] = None
                cap = _get_webcam(idx, settings.get("webcam_resolution", "720p"))
                ok, frame = cap.read()
        if not ok or frame is None:
            raise RuntimeError(f"Gagal membaca frame dari Webcam #{idx}.")
        ok_enc, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
        if not ok_enc:
            raise RuntimeError("Gagal encode frame webcam.")
        return bytes(buf)

    if mode == "DIGICAMCONTROL":
        global _LAST_LV_SHOW_TS
        url = settings.get("digicam_url", "http://127.0.0.1:5513").rstrip("/")
        resp = requests.get(f"{url}/liveview.jpg", timeout=2.0)
        if resp.status_code != 200 or not resp.content:
            with _LV_SHOW_LOCK:
                now = time.time()
                if now - _LAST_LV_SHOW_TS > 3.0:
                    _LAST_LV_SHOW_TS = now
                    try:
                        requests.get(f"{url}/?CMD=LiveViewWnd_Show", timeout=2.0)
                    except requests.RequestException:
                        pass
            time.sleep(0.35)
            resp = requests.get(f"{url}/liveview.jpg", timeout=2.0)
        resp.raise_for_status()
        return resp.content

    tick = int(time.time() * 2) % 6
    now_str = datetime.now().strftime("%H:%M:%S")
    img = _render_mock_frame(800, 600, "LIVE VIEW • MOCK STUDIO", f"READY {now_str}", hue_shift=tick)
    draw = ImageDraw.Draw(img)
    pulse = int(6 * math.sin(time.time() * 4))
    m = 36 + pulse
    draw.rectangle([m, m + 70, 800 - m, 600 - m], outline=(255, 255, 255), width=3)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue()


def _capture_dslr(settings: dict[str, Any], shot_index: int) -> Path:
    """Trigger one tethered exposure, then accept only a complete new camera file."""
    url = settings.get("digicam_url", "http://127.0.0.1:5513").rstrip("/")
    with _DSLR_LOCK:
        try:
            requests.get(f"{url}/", params={"slc": "set", "param1": "session.folder",
                                            "param2": str(CAPTURES_DIR)}, timeout=2.0)
        except requests.RequestException:
            # Some setups already use this folder but do not expose the set command.
            pass
        existing = {p.name for p in CAPTURES_DIR.iterdir()}
        response = requests.get(f"{url}/?CMD=Capture", timeout=10.0)
        response.raise_for_status()
        deadline = time.monotonic() + 15
        previous = {}
        while time.monotonic() < deadline:
            for path in CAPTURES_DIR.iterdir():
                if path.name in existing or path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                    continue
                try:
                    stat = path.stat()
                    stamp = (stat.st_size, stat.st_mtime_ns)
                    if not stat.st_size or previous.get(path) != stamp:
                        previous[path] = stamp
                        continue
                    with Image.open(path) as photo:
                        photo.load()
                        if photo.format not in {"JPEG", "PNG"}:
                            continue
                    # Keep the native bytes. Unique names avoid DSLR counter rollovers.
                    dest = CAPTURES_DIR / f"DSLR_{time.time_ns()}_{shot_index}{path.suffix.lower()}"
                    path.rename(dest)
                    return dest
                except (OSError, ValueError, SyntaxError):
                    # The camera can still be transferring or holding the file open.
                    continue
            time.sleep(0.2)
        raise TimeoutError("Foto DSLR belum diterima. Pilih JPEG, transfer ke PC, dan cek folder captures.")


def capture_photo(settings: dict[str, Any], session_id: str, shot_index: int) -> Path:
    """Capture a full-resolution photo and return the saved file path."""
    CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
    mode = settings.get("camera_mode", "MOCK").upper()

    if mode == "WEBCAM":
        idx = int(settings.get("webcam_index", 0))
        with _WEBCAM_LOCK:
            cap = _get_webcam(idx, settings.get("webcam_resolution", "720p"))
            for _ in range(2):
                cap.read()
            ok, frame = cap.read()
        if not ok or frame is None:
            raise RuntimeError(f"Gagal mengambil foto dari Webcam #{idx}.")
        filename = f"{session_id}_shot_{shot_index}_{int(time.time() * 1000)}.jpg"
        out_path = CAPTURES_DIR / filename
        quality = 100 if settings.get("webcam_jpeg_quality") == 100 else 95
        cv2.imwrite(str(out_path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        return out_path

    if mode == "DIGICAMCONTROL":
        return _capture_dslr(settings, shot_index)

    filename = f"{session_id}_shot_{shot_index}_{int(time.time() * 1000)}.jpg"
    out_path = CAPTURES_DIR / filename
    img = _render_mock_frame(
        1200,
        900,
        f"POSE #{shot_index}",
        datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        hue_shift=shot_index,
    )
    img.save(out_path, format="JPEG", quality=95)
    return out_path
