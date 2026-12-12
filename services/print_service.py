"""Silent Windows printing service with 2-up 4R strip tiling and aspect-safe scaling."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance

try:
    import win32con  # type: ignore
    import win32gui  # type: ignore
    import win32print  # type: ignore
    import win32ui  # type: ignore
    from PIL import ImageWin  # type: ignore

    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


def list_printers() -> list[str]:
    printers = ["SIMULATION"]
    if HAS_WIN32:
        try:
            flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
            for p in win32print.EnumPrinters(flags):
                printers.append(p[2])
            return printers
        except Exception:
            pass

    from services.device_service import scan_printers

    for p in scan_printers():
        if p["name"] and p["name"] not in printers:
            printers.append(p["name"])
    return printers


def check_printer_health(settings: dict[str, Any]) -> dict[str, Any]:
    if settings.get("print_simulation", True) or settings.get("printer_name", "SIMULATION") == "SIMULATION":
        return {"ok": True, "mode": "SIMULATION", "message": "Printer Simulasi Siap"}

    if not HAS_WIN32:
        return {"ok": False, "mode": "WINDOWS", "message": "pywin32 belum terpasang"}

    printer_name = settings.get("printer_name") or win32print.GetDefaultPrinter()
    try:
        handle = win32print.OpenPrinter(printer_name)
        info = win32print.GetPrinter(handle, 2)
        win32print.ClosePrinter(handle)
        status = info.get("Status", 0)
        if status == 0:
            return {"ok": True, "mode": "WINDOWS", "message": f"Siap ({printer_name})"}
        return {"ok": False, "mode": "WINDOWS", "message": f"Status Printer Error ({status})"}
    except Exception as exc:
        return {"ok": False, "mode": "WINDOWS", "message": f"Printer tidak ditemukan: {exc}"}


def prepare_4r_print_sheet(img: Image.Image) -> Image.Image:
    """Tile narrow 2x6 strips side-by-side (left & right) with a center cutting gap."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    # Detect 2x6 strip (aspect ratio <= 0.48, e.g. 600x1800)
    if w <= h * 0.48:
        gap = max(24, int(w * 0.045))
        sheet = Image.new("RGB", (w * 2 + gap, h), (255, 255, 255))
        sheet.paste(rgb, (0, 0))
        sheet.paste(rgb, (w + gap, 0))
        # Subtle center cut guide line inside the white gap
        cut_x = w + gap // 2
        draw = ImageDraw.Draw(sheet)
        for y in range(0, h, 28):
            draw.line([(cut_x, y), (cut_x, min(h, y + 12))], fill=(195, 195, 195), width=2)
        return sheet
    return rgb


def _create_4r_printer_dc(printer_name: str) -> Any:
    """Create a printer DC explicitly configured for 4R (4x6 in / 101.6x152.4 mm)."""
    try:
        handle = win32print.OpenPrinter(printer_name)
        dm = win32print.GetPrinter(handle, 2).get("pDevMode")
        win32print.ClosePrinter(handle)
        if dm is not None:
            dm.PaperSize = 0
            dm.PaperWidth = 1016
            dm.PaperLength = 1524
            dm.PrintQuality = win32con.DMRES_HIGH
            dm.Color = win32con.DMCOLOR_COLOR
            dm.Fields |= (
                win32con.DM_PAPERSIZE
                | win32con.DM_PAPERWIDTH
                | win32con.DM_PAPERLENGTH
                | win32con.DM_PRINTQUALITY
                | win32con.DM_COLOR
            )
            raw_dc = win32gui.CreateDC("WINSPOOL", printer_name, dm)
            return win32ui.CreateDCFromHandle(raw_dc)
    except Exception:
        pass
    hdc = win32ui.CreateDC()
    hdc.CreatePrinterDC(printer_name)
    return hdc


def print_image(image_path: Path, settings: dict[str, Any], copies: int = 1) -> dict[str, Any]:
    """Print image silently via Windows Spooler without stretching."""
    copies = max(1, min(int(copies), int(settings.get("max_copies", 2))))
    if settings.get("print_simulation", True) or settings.get("printer_name", "SIMULATION") == "SIMULATION" or not HAS_WIN32:
        return {
            "status": "simulated",
            "printer": "SIMULATION",
            "copies": copies,
            "file": image_path.name,
        }

    printer_name = settings.get("printer_name") or win32print.GetDefaultPrinter()
    with Image.open(image_path) as img:
        sheet = prepare_4r_print_sheet(img)

        for _ in range(copies):
            hdc = _create_4r_printer_dc(printer_name)
            printable_w = hdc.GetDeviceCaps(8)   # HORZRES
            printable_h = hdc.GetDeviceCaps(10)  # VERTRES

            # Match paper orientation automatically
            page_img = sheet
            if (printable_w > printable_h) != (page_img.width > page_img.height):
                page_img = page_img.rotate(90, expand=True)

            # Scale proportionally with 96% safe margin using LANCZOS + print brightness/sharpness boost
            scale = min(printable_w / page_img.width, printable_h / page_img.height) * 0.96
            draw_w = int(page_img.width * scale)
            draw_h = int(page_img.height * scale)
            offset_x = (printable_w - draw_w) // 2
            offset_y = (printable_h - draw_h) // 2

            hq_img = page_img.resize((draw_w, draw_h), Image.Resampling.LANCZOS)
            hq_img = ImageEnhance.Brightness(hq_img).enhance(1.08)
            hq_img = ImageEnhance.Contrast(hq_img).enhance(1.05)
            hq_img = ImageEnhance.Color(hq_img).enhance(1.06)
            hq_img = ImageEnhance.Sharpness(hq_img).enhance(1.12)

            hdc.StartDoc(image_path.name)
            hdc.StartPage()
            dib = ImageWin.Dib(hq_img)
            dib.draw(hdc.GetHandleOutput(), (offset_x, offset_y, offset_x + draw_w, offset_y + draw_h))
            hdc.EndPage()
            hdc.EndDoc()
            hdc.DeleteDC()

    return {
        "status": "printed",
        "printer": printer_name,
        "copies": copies,
        "file": image_path.name,
    }
