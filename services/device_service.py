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


def usb_printer_present(port: str) -> bool | None:
    """Match the queue's USB port to a currently started Windows PnP device."""
    if not port.upper().startswith("USB"):
        return None
    try:
        import ctypes
        import winreg

        cfg = ctypes.WinDLL("cfgmgr32")
        found = False
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\USBPRINT") as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                model = winreg.EnumKey(root, i)
                with winreg.OpenKey(root, model) as devices:
                    for j in range(winreg.QueryInfoKey(devices)[0]):
                        instance = winreg.EnumKey(devices, j)
                        try:
                            with winreg.OpenKey(devices, instance + r"\Device Parameters") as params:
                                name = winreg.QueryValueEx(params, "PortName")[0]
                        except FileNotFoundError:
                            continue
                        if str(name).casefold() != port.casefold():
                            continue
                        found = True
                        node = ctypes.c_ulong()
                        device_id = f"USBPRINT\\{model}\\{instance}"
                        result = cfg.CM_Locate_DevNodeW(ctypes.byref(node), device_id, 0)
                        if result == 0x0D:  # CR_NO_SUCH_DEVNODE
                            continue
                        if result:
                            return None
                        status, problem = ctypes.c_ulong(), ctypes.c_ulong()
                        if cfg.CM_Get_DevNode_Status(ctypes.byref(status), ctypes.byref(problem), node, 0):
                            return None
                        if status.value & 0x8 and not status.value & 0x400:  # DN_STARTED, no DN_HAS_PROBLEM
                            return True
        return False if found else None
    except (ImportError, OSError, AttributeError):
        return None


def printer_status(info: dict[str, Any]) -> dict[str, Any]:
    """A Windows queue can remain installed with Status=0 after unplugging."""
    status = info.get("Status")
    if info.get("Attributes", 0) & 0x400 or (status or 0) & 0x80:
        return {"ok": False, "message": "Offline"}
    if status is None:
        return {"ok": False, "message": "Status belum terverifikasi"}
    if status:
        return {"ok": False, "message": f"Antrean Windows ({status})"}
    connected = usb_printer_present(info.get("pPortName") or "")
    if connected is True:
        return {"ok": True, "message": "USB terhubung"}
    if connected is False:
        return {"ok": False, "message": "USB tidak aktif"}
    return {"ok": False, "message": "Koneksi belum terverifikasi"}


def scan_printers() -> list[dict[str, Any]]:
    """Detect installed Windows printers with their port names and current status."""
    if HAS_WIN32:
        try:
            flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
            result: list[dict[str, Any]] = []
            for p in win32print.EnumPrinters(flags, None, 2):
                health = printer_status(p)
                result.append({
                    "name": p.get("pPrinterName", ""),
                    "port": p.get("pPortName", "-"),
                    "driver": p.get("pDriverName", "-"),
                    "status": health["message"],
                    "ok": health["ok"],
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
            "status": "Offline" if r.get("StatusText") == "Offline" else "Koneksi belum terverifikasi",
            "ok": False,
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
