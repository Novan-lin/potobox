"""Voucher & universal access code management service."""

from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any

from services.config_service import CONFIG_DIR, _read_json, _write_json

VOUCHERS_PATH = CONFIG_DIR / "vouchers.json"
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _load_vouchers() -> list[dict[str, Any]]:
    data = _read_json(VOUCHERS_PATH, {"vouchers": []})
    return data.get("vouchers", [])


def available_voucher_codes() -> list[str]:
    """Export the current list without generating new vouchers."""
    return [v["code"] for v in _load_vouchers() if not v.get("used")]


def _save_vouchers(vouchers: list[dict[str, Any]]) -> None:
    _write_json(VOUCHERS_PATH, {"vouchers": vouchers})


def generate_vouchers(count: int = 100) -> list[dict[str, Any]]:
    """Generate `count` unique one-time-use voucher codes (e.g. OB7K3P)."""
    vouchers = _load_vouchers()
    existing = {v["code"].upper() for v in vouchers}
    now = datetime.now().isoformat()

    added: list[dict[str, Any]] = []
    while len(added) < count:
        suffix = "".join(secrets.choice(ALPHABET) for _ in range(4))
        code = f"OB{suffix}"
        if code in existing:
            continue
        existing.add(code)
        entry = {
            "code": code,
            "used": False,
            "created_at": now,
            "used_at": None,
            "session_id": None,
        }
        vouchers.append(entry)
        added.append(entry)

    _save_vouchers(vouchers)
    return added


def ensure_initial_vouchers(target_count: int = 100) -> list[dict[str, Any]]:
    vouchers = _load_vouchers()
    if len(vouchers) == 0:
        return generate_vouchers(target_count)
    return vouchers


def get_vouchers_summary() -> dict[str, Any]:
    vouchers = ensure_initial_vouchers(100)
    used_count = sum(1 for v in vouchers if v.get("used"))
    return {
        "vouchers": vouchers,
        "stats": {
            "total": len(vouchers),
            "available": len(vouchers) - used_count,
            "used": used_count,
        },
    }


def delete_voucher(code: str) -> bool:
    vouchers = _load_vouchers()
    target = code.strip().upper()
    remaining = [v for v in vouchers if v.get("code", "").upper() != target]
    if len(remaining) == len(vouchers):
        return False
    _save_vouchers(remaining)
    return True


def validate_and_redeem_voucher(code: str, session_id: str, settings: dict[str, Any]) -> dict[str, Any]:
    """Validate universal code or redeem a one-time voucher."""
    raw = (code or "").strip()
    if not raw:
        return {"ok": False, "error": "Masukkan kode voucher terlebih dahulu."}

    universal = str(settings.get("universal_voucher_code", "ombra#123")).strip()
    if universal and raw.lower() == universal.lower():
        return {"ok": True, "type": "UNIVERSAL", "code": universal}

    vouchers = ensure_initial_vouchers(100)
    normalized = raw.upper()
    for v in vouchers:
        if v.get("code", "").upper() == normalized:
            if v.get("used"):
                return {"ok": False, "error": "Kode voucher ini sudah pernah digunakan."}
            v["used"] = True
            v["used_at"] = datetime.now().isoformat()
            v["session_id"] = session_id
            _save_vouchers(vouchers)
            return {"ok": True, "type": "ONE_TIME", "code": normalized}

    return {"ok": False, "error": "Kode voucher tidak valid."}
