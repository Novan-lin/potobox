"""Non-persistent 4R proofs using synthetic poses and the kiosk's print geometry."""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from services.print_service import fit_print_sheet, prepare_4r_print_sheet


def cut_slots(rgba: Image.Image, slots: list[dict]) -> None:
    """Apply the same rounded cutouts for preview and saved uploads."""
    mask = Image.new("L", rgba.size, 255)
    draw = ImageDraw.Draw(mask)
    for slot in slots:
        x, y = slot["x"], slot["y"]
        draw.rounded_rectangle([x, y, x + slot["w"], y + slot["h"]], radius=18, fill=0)
    rgba.putalpha(Image.composite(rgba.getchannel("A"), Image.new("L", rgba.size, 0), mask))


def validate_slots(img: Image.Image, slots: list[dict]) -> None:
    if not isinstance(slots, list) or not slots:
        raise ValueError("Missing slots")
    for slot in slots:
        x, y, w, h = (slot[k] for k in ("x", "y", "w", "h"))
        if not all(type(v) is int for v in (x, y, w, h)) or min(x, y) < 0 or min(w, h) < 1:
            raise ValueError("Invalid slot")
        if x + w > img.width or y + h > img.height:
            raise ValueError("Outside frame")


def example_frame(img: Image.Image, slots: list[dict], cutout: bool) -> Image.Image:
    validate_slots(img, slots)
    overlay = img.convert("RGBA")
    canvas = Image.new("RGB", img.size, "white")
    draw = ImageDraw.Draw(canvas)
    colors = [("#dcf4e7", "#13755a"), ("#ffebd2", "#a45130"), ("#e0eafa", "#365c91")]
    for i, slot in enumerate(slots):
        x, y, w, h = (slot[k] for k in ("x", "y", "w", "h"))
        bg, ink = colors[i % len(colors)]
        draw.rectangle((x, y, x + w - 1, y + h - 1), fill=bg)
        size = min(w, h)
        cx, cy = x + w // 2, y + h // 2
        radius = size * 0.22
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=ink)
        try:
            font = ImageFont.load_default(size=max(1, int(size * 0.24)))
        except TypeError:  # Pillow 10.0
            font = ImageFont.load_default()
        draw.text((cx, cy), str(i + 1), fill="white", font=font, anchor="mm")
    if cutout:
        cut_slots(overlay, slots)
    canvas.paste(overlay, mask=overlay.getchannel("A"))
    return canvas


def preview_4r(sample: Image.Image) -> tuple[bytes, dict]:
    sheet = prepare_4r_print_sheet(sample)
    doubled = sheet.width != sample.width
    paper = Image.new("RGB", (1200, 1800), "white")
    sheet, scale, x, y = fit_print_sheet(sheet, *paper.size)
    size = (max(1, int(sheet.width * scale)), max(1, int(sheet.height * scale)))
    paper.paste(sheet.resize(size, Image.Resampling.LANCZOS), (x, y))
    paper.thumbnail((600, 900), Image.Resampling.LANCZOS)
    output = BytesIO()
    paper.save(output, "JPEG", quality=92)
    return output.getvalue(), {
        "width": sample.width, "height": sample.height, "doubled": doubled,
        "ppi": round(300 / scale),
        "margin_mm": [round(v * 25.4 / 300, 1) for v in (x, y)],
    }
