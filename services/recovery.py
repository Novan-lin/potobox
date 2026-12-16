"""One short-lived checkpoint for the current single-customer kiosk."""
import logging
import threading
import time
from pathlib import Path

from services.config_service import CAPTURES_DIR, STORAGE_DIR, _read_json, atomic_json

_FILE = STORAGE_DIR / "runtime" / "active.json"
_LOCK = threading.RLock()
TTL = 30 * 60


def current():
    with _LOCK:
        try:
            data = _read_json(_FILE, {})
            if data and 0 <= time.time() - data["updated"] <= TTL:
                return data
        except (OSError, ValueError, KeyError, TypeError):
            logging.exception("Checkpoint sesi tidak dapat dibaca")
        return {}


def record(session_id, *, begin=False, shot=None, edit=None, finish=False):
    """Ignore stale callbacks from a previous session. Never interrupt a capture."""
    with _LOCK:
        try:
            data = {"session_id": session_id, "photos": []} if begin else current()
            if not session_id or data.get("session_id") != session_id:
                return
            if finish:
                _FILE.unlink(missing_ok=True)
                return
            if shot:
                index, name = shot
                if index == 1:
                    data["photos"] = []
                data.pop("edit", None)
                data["photos"].append(name)
            if edit is not None:
                data["edit"] = edit
            data["updated"] = time.time()
            atomic_json(_FILE, data)
        except (OSError, ValueError, TypeError):
            logging.exception("Gagal menyimpan checkpoint sesi")


def available():
    data = current()
    if not data or any(not (CAPTURES_DIR / Path(name).name).is_file() for name in data["photos"]):
        return {}
    return data
