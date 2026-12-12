"""Windows hardware & port detection service (Cameras, Printers, Serial COM)."""

from __future__ import annotations

import json
import subprocess
from typing import Any

from services.camera_service import check_camera_health

try:
    import win32print  # type: ignore

    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


def _run_powershell_json(script: str) -> list[dict[str, Any]]:
    """Run a short PowerShell command returning JSON array safely."""
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = completed.stdout.strip()
        if not raw:
            return []
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return [parsed]
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def scan_cameras(settings: dict[str, Any]) -> dict[str, Any]:
    """Detect connected Windows Camera/Image/WPD USB devices and digiCamControl status."""
    ps_cmd = (
        "Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | "
        "Where-Object { $_.Class -in @('Camera','Image','WPD') } | "
        "Select-Object FriendlyName, Class, Status, InstanceId | ConvertTo-Json -Compress"
    )
    usb_devices = _run_powershell_json(ps_cmd)
    formatted = [
        {
            "name": d.get("FriendlyName") or "Unknown Camera",
            "class": d.get("Class") or "-",
            "status": d.get("Status") or "Unknown",
            "port_id": (d.get("InstanceId") or "")[:48],
        }
        for d in usb_devices
    ]
    service_health = check_camera_health(settings)
    return {
        "mode": settings.get("camera_mode", "MOCK"),
        "service": service_health,
        "usb_devices": formatted,
    }


def scan_printers() -> list[dict[str, Any]]:
    """Detect installed Windows printers with their port names and current status."""
    if HAS_WIN32:
        try:
            flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
            result: list[dict[str, Any]] = []
            for p in win32print.EnumPrinters(flags, None, 2):
                result.append({
                    "name": p.get("pPrinterName", ""),
                    "port": p.get("pPortName", "-"),
                    "driver": p.get("pDriverName", "-"),
                    "status": "Ready" if p.get("Status", 0) == 0 else f"Code {p.get('Status')}",
                })
            return result
        except Exception:
            pass

    ps_cmd = (
        "Get-Printer -ErrorAction SilentlyContinue | "
        "Select-Object Name, PortName, DriverName, @{Name='StatusText';Expression={$_.PrinterStatus.ToString()}} | ConvertTo-Json -Compress"
    )
    rows = _run_powershell_json(ps_cmd)
    return [
        {
            "name": r.get("Name") or "Unknown",
            "port": r.get("PortName") or "-",
            "driver": r.get("DriverName") or "-",
            "status": str(r.get("StatusText") or "Normal"),
        }
        for r in rows
    ]


def scan_serial_ports() -> list[dict[str, Any]]:
    """Detect active COM ports (e.g., ESP32 / RFID serial readers)."""
    ps_cmd = (
        "Get-CimInstance Win32_SerialPort -ErrorAction SilentlyContinue | "
        "Select-Object DeviceID, Name, Status | ConvertTo-Json -Compress"
    )
    rows = _run_powershell_json(ps_cmd)
    return [
        {
            "port": r.get("DeviceID") or "-",
            "name": r.get("Name") or "Serial Device",
            "status": r.get("Status") or "OK",
        }
        for r in rows
    ]


def scan_all_devices(settings: dict[str, Any]) -> dict[str, Any]:
    return {
        "cameras": scan_cameras(settings),
        "printers": scan_printers(),
        "serial_ports": scan_serial_ports(),
    }
