"""Image filtering and 300 DPI frame compositing service."""

from __future__ import annotations

from io import BytesIO
from math import sqrt
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageOps


VALID_FILTERS = ("original", "bw", "warm", "fresh_green")


def apply_filter(img: Image.Image, filter_name: str) -> Image.Image:
    """Apply color filter identically for both preview and 300 DPI print."""
    if img.getexif().get(274, 1) != 1:
        img = ImageOps.exif_transpose(img)
    rgb = img.convert("RGB")
    key = (filter_name or "original").lower()

    if key == "bw":
        gray = ImageOps.grayscale(rgb)
        enhanced = ImageEnhance.Contrast(gray).enhance(1.18)
        return enhanced.convert("RGB")

    if key == "warm":
        r, g, b = rgb.split()
        r = r.point(lambda p: min(255, int(p * 1.08 + 10)))
        g = g.point(lambda p: min(255, int(p * 1.02 + 4)))
        b = b.point(lambda p: max(0, int(p * 0.88 - 6)))
        merged = Image.merge("RGB", (r, g, b))
        return ImageEnhance.Contrast(merged).enhance(1.06)

    if key == "fresh_green":
        r, g, b = rgb.split()
        r = r.point(lambda p: max(0, int(p * 0.96)))
        g = g.point(lambda p: min(255, int(p * 1.07 + 6)))
        b = b.point(lambda p: min(255, int(p * 1.02 + 2)))
        merged = Image.merge("RGB", (r, g, b))
        return ImageEnhance.Brightness(merged).enhance(1.04)

    return rgb


def generate_filtered_preview(source_path: Path, filter_name: str, preview_path: Path) -> Path:
    """Generate a fast preview JPEG using the exact print filter pipeline."""
    with Image.open(source_path) as im:
        im.thumbnail((540, 540), Image.Resampling.LANCZOS)
        filtered = apply_filter(im, filter_name)
        preview_path.parent.mkdir(parents=True, exist_ok=True)
        filtered.save(preview_path, "JPEG", quality=86)
    return preview_path


def _compose_frame(
    frame_cfg: dict[str, Any],
    frame_png_path: Path,
    photo_paths: list[Path],
    filter_name: str,
) -> Image.Image:
    """Use identical filters and crop centering for both outputs."""
    width = int(frame_cfg["width"])
    height = int(frame_cfg["height"])
    slots = frame_cfg["slots"]

    canvas = Image.new("RGBA", (width, height), (255, 255, 255, 255))

    for idx, slot in enumerate(slots):
        photo_path = photo_paths[idx % len(photo_paths)]
        with Image.open(photo_path) as raw_photo:
            filtered = apply_filter(raw_photo, filter_name)
            fitted = ImageOps.fit(
                filtered,
                (int(slot["w"]), int(slot["h"])),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            ).convert("RGBA")
            canvas.paste(fitted, (int(slot["x"]), int(slot["y"])))

    if frame_png_path.exists():
        with Image.open(frame_png_path) as overlay:
            overlay_rgba = overlay.convert("RGBA").resize((width, height), Image.Resampling.LANCZOS)
            canvas = Image.alpha_composite(canvas, overlay_rgba)

    return canvas.convert("RGB")


def compose_print_image(
    frame_cfg: dict[str, Any],
    frame_png_path: Path,
    photo_paths: list[Path],
    filter_name: str,
    output_path: Path,
) -> Path:
    canvas = _compose_frame(frame_cfg, frame_png_path, photo_paths, filter_name)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, "JPEG", quality=96, dpi=(300, 300))
    return output_path


def render_drive_image(
    frame_cfg: dict[str, Any],
    frame_png_path: Path,
    photo_paths: list[Path],
    filter_name: str,
) -> tuple[BytesIO, tuple[int, int]] | None:
    """Recompose from originals only when their cropped pixels support a larger frame."""
    width, height = int(frame_cfg["width"]), int(frame_cfg["height"])
    scale = min(3.0, sqrt(12_000_000 / (width * height)))
    for index, slot in enumerate(frame_cfg["slots"]):
        with Image.open(photo_paths[index % len(photo_paths)]) as photo:
            w, h = photo.size
            if photo.getexif().get(274, 1) in (5, 6, 7, 8):
                w, h = h, w
            scale = min(scale, w / int(slot["w"]), h / int(slot["h"]))
        if scale <= 1:
            return None

    # Scale both edges to avoid seams where adjacent slots share a boundary.
    slots = []
    for slot in frame_cfg["slots"]:
        x, y, w, h = (int(slot[k]) for k in ("x", "y", "w", "h"))
        left, top = round(x * scale), round(y * scale)
        slots.append({
            "x": left, "y": top,
            "w": round((x + w) * scale) - left,
            "h": round((y + h) * scale) - top,
        })
    frame = dict(frame_cfg, width=int(width * scale), height=int(height * scale), slots=slots)
    image = _compose_frame(frame, frame_png_path, photo_paths, filter_name)
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=96, subsampling=0, dpi=(300, 300))
    buffer.seek(0)
    return buffer, image.size


def detect_white_slots(image_stream: Any, max_slots: int = 6) -> tuple[int, int, list[dict[str, int]]]:
    """Auto-detect rectangular white photo cutout boxes in an uploaded frame image."""
    import cv2  # type: ignore
    import numpy as np

    with Image.open(image_stream) as im:
        rgb = im.convert("RGB")
        width, height = rgb.size
        arr = np.array(rgb)

    # Detect near-pure-white pixels
    white_mask = ((arr[:, :, 0] >= 240) & (arr[:, :, 1] >= 240) & (arr[:, :, 2] >= 240)).astype(np.uint8) * 255
    kernel = np.ones((5, 5), np.uint8)
    cleaned = cv2.morphologyEx(white_mask, cv2.MORPH_OPEN, kernel)

    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(cleaned, connectivity=8)
    total_area = width * height
    candidates: list[dict[str, int]] = []

    for label_id in range(1, num_labels):
        x, y, w, h, area = stats[label_id]
        area_ratio = area / max(1, total_area)
        rect_fill = area / max(1, w * h)
        # Photo slot boxes occupy significant area and are roughly rectangular
        if 0.04 <= area_ratio <= 0.42 and rect_fill >= 0.78 and w > width * 0.25 and h > height * 0.1:
            candidates.append({"x": int(x), "y": int(y), "w": int(w), "h": int(h)})

    # Sort top-to-bottom, then left-to-right
    candidates.sort(key=lambda s: (round(s["y"] / max(1, height * 0.08)), s["x"]))
    return width, height, candidates[:max_slots]
