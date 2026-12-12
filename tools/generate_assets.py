"""Generate default 300 DPI bright green PNG frames and WAV sound effects."""

from __future__ import annotations

import json
import math
import struct
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_FRAMES = ROOT_DIR / "config" / "frames_config.json"
FRAMES_DIR = ROOT_DIR / "assets" / "frames"
SOUNDS_DIR = ROOT_DIR / "assets" / "sounds"


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _draw_rounded_cutout(img: Image.Image, x: int, y: int, w: int, h: int, radius: int = 24, border_color=(255, 255, 255, 255)) -> None:
    """Cut a transparent rounded rectangle into img and draw a crisp border around it."""
    mask = Image.new("L", img.size, 255)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle([x, y, x + w, y + h], radius=radius, fill=0)

    # Apply transparency to cutout region
    r, g, b, a = img.split()
    new_alpha = Image.composite(a, Image.new("L", img.size, 0), mask)
    img.putalpha(new_alpha)

    # Draw outer border frame around the cutout
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([x - 4, y - 4, x + w + 4, y + h + 4], radius=radius + 2, outline=border_color, width=6)


def generate_frames() -> None:
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    with CONFIG_FRAMES.open("r", encoding="utf-8") as f:
        frames = json.load(f)["frames"]

    palettes = {
        "strip_1x3_green": {
            "top": (16, 185, 129, 255),
            "bottom": (5, 150, 105, 255),
            "accent": (167, 243, 208, 255),
            "badge": (236, 253, 245, 255),
            "text": (6, 78, 59, 255),
            "title": "PHOTOBOX STUDIO",
            "subtitle": "FRESH GREEN EDITION",
        },
        "strip_1x4_mint": {
            "top": (74, 222, 128, 255),
            "bottom": (22, 163, 74, 255),
            "accent": (220, 252, 231, 255),
            "badge": (255, 255, 255, 255),
            "text": (20, 83, 45, 255),
            "title": "MINTY SNAP!",
            "subtitle": "SMILE & SHINE",
        },
        "collage_2x2_4r": {
            "top": (236, 253, 245, 255),
            "bottom": (209, 250, 229, 255),
            "accent": (34, 197, 94, 255),
            "badge": (22, 163, 74, 255),
            "text": (255, 255, 255, 255),
            "title": "BRIGHT GREEN STUDIO",
            "subtitle": "MEMORIES IN FRAME",
        },
    }

    for frame in frames:
        fid = frame["id"]
        w, h = frame["width"], frame["height"]
        pal = palettes.get(fid, palettes["strip_1x3_green"])

        img = Image.new("RGBA", (w, h), pal["top"])
        draw = ImageDraw.Draw(img)

        # Vertical smooth gradient
        t_r, t_g, t_b, _ = pal["top"]
        b_r, b_g, b_b, _ = pal["bottom"]
        for row in range(h):
            ratio = row / max(1, h - 1)
            col = (
                int(t_r + (b_r - t_r) * ratio),
                int(t_g + (b_g - t_g) * ratio),
                int(t_b + (b_b - t_b) * ratio),
                255,
            )
            draw.line([(0, row), (w, row)], fill=col)

        # Decorative soft circles
        draw.ellipse([-90, -90, 210, 210], fill=(*pal["accent"][:3], 70))
        draw.ellipse([w - 180, h - 220, w + 100, h + 60], fill=(*pal["accent"][:3], 70))

        # Top header pill
        title_font = _load_font(36 if w < 800 else 50, bold=True)
        sub_font = _load_font(20 if w < 800 else 26, bold=False)

        header_w = int(w * 0.78)
        header_x = (w - header_w) // 2
        header_y = 32 if w < 800 else 44
        header_h = 72 if w < 800 else 96
        draw.rounded_rectangle([header_x, header_y, header_x + header_w, header_y + header_h], radius=24, fill=pal["badge"])

        draw.text((w // 2, header_y + header_h // 2 - 12), pal["title"], fill=pal["text"], font=title_font, anchor="mm")
        draw.text((w // 2, header_y + header_h // 2 + 18), pal["subtitle"], fill=pal["text"], font=sub_font, anchor="mm")

        # Cut out photo slots
        border_col = (255, 255, 255, 255) if fid != "collage_2x2_4r" else (34, 197, 94, 255)
        for slot in frame["slots"]:
            _draw_rounded_cutout(img, slot["x"], slot["y"], slot["w"], slot["h"], radius=22, border_color=border_col)

        # Footer stamp
        footer_font = _load_font(22 if w < 800 else 28, bold=True)
        footer_col = (255, 255, 255, 235) if fid != "collage_2x2_4r" else (21, 128, 61, 255)
        draw = ImageDraw.Draw(img)
        draw.text((w // 2, h - 55), "PHOTOBOX STUDIO • 300 DPI", fill=footer_col, font=footer_font, anchor="mm")

        out_path = FRAMES_DIR / frame["file"]
        img.save(out_path, "PNG", dpi=(300, 300))
        print(f"Generated frame: {out_path}")


def _write_wav(path: Path, samples: list[float], sample_rate: int = 22050) -> None:
    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for s in samples:
            val = max(-32767, min(32767, int(s * 32767)))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


def generate_sounds() -> None:
    SOUNDS_DIR.mkdir(parents=True, exist_ok=True)
    sr = 22050

    # 1. Beep (short clean 880 Hz chime)
    dur_beep = 0.14
    beep_samples = [
        0.35 * math.sin(2 * math.pi * 880 * (i / sr)) * math.exp(-8 * (i / sr))
        for i in range(int(sr * dur_beep))
    ]
    _write_wav(SOUNDS_DIR / "beep.wav", beep_samples, sr)

    # 2. Shutter (crisp double click)
    dur_shutter = 0.18
    shutter_samples = []
    for i in range(int(sr * dur_shutter)):
        t = i / sr
        env = math.exp(-35 * t) + (0.7 * math.exp(-35 * (t - 0.06)) if t > 0.06 else 0.0)
        tone = math.sin(2 * math.pi * 1400 * t) + 0.5 * math.sin(2 * math.pi * 2600 * t)
        shutter_samples.append(0.3 * env * tone)
    _write_wav(SOUNDS_DIR / "shutter.wav", shutter_samples, sr)

    # 3. Success (bright major arpeggio C5-E5-G5)
    notes = [(523.25, 0.12), (659.25, 0.12), (783.99, 0.28)]
    success_samples = []
    for freq, dur in notes:
        for i in range(int(sr * dur)):
            t = i / sr
            success_samples.append(0.35 * math.sin(2 * math.pi * freq * t) * math.exp(-5 * t))
    _write_wav(SOUNDS_DIR / "success.wav", success_samples, sr)
    print(f"Generated sounds in: {SOUNDS_DIR}")


if __name__ == "__main__":
    generate_frames()
    generate_sounds()
