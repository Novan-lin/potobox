"""Optional short loops made from the poses selected for the final print."""
import logging
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

from services.config_service import update_session_log
from services.image_service import apply_filter

_lock = threading.Lock()


def files_for(output, mode):
    formats = {"gif": ("gif",), "mp4": ("mp4",), "both": ("gif", "mp4")}
    return [output.with_suffix("." + ext) for ext in formats.get(mode, ())]


def _mp4(frames, target):
    import cv2
    import numpy as np

    sequence = frames + frames[-2:0:-1]
    video = cv2.VideoWriter(str(target), cv2.VideoWriter_fourcc(*"mp4v"), 24, frames[0].size)
    try:
        if not video.isOpened():
            raise RuntimeError("Encoder MP4 tidak tersedia")
        for _ in range(3):
            for frame in sequence:
                pixels = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR)
                for _ in range(5):
                    video.write(pixels)
    finally:
        video.release()
    check = cv2.VideoCapture(str(target))
    try:
        if not check.read()[0]:
            raise RuntimeError("Video tidak dapat dibaca")
    finally:
        check.release()


def render(paths, targets, effect):
    frames = []
    for source in dict.fromkeys(paths):
        with Image.open(source) as img:
            img.draft("RGB", (960, 720))
            pose = ImageOps.exif_transpose(img).convert("RGB")
            size = (960, 720) if pose.width >= pose.height else (720, 960)
            if frames:
                size = frames[0].size
            frames.append(apply_filter(ImageOps.fit(pose, size), effect).convert("RGB"))
    if len(frames) < 2:
        return []
    done = []
    with TemporaryDirectory(dir=targets[0].parent) as tmp:
        for target in targets:
            path = Path(tmp) / target.name
            try:
                if target.suffix == ".gif":
                    small = [ImageOps.contain(frame, (640, 640)) for frame in frames]
                    small[0].save(path, save_all=True, append_images=small[1:], duration=450, loop=0)
                else:
                    _mp4(frames, path)
                path.replace(target)
                done.append(target.name)
            except Exception:
                logging.exception("Gagal membuat %s", target.suffix)
    return done


def ensure(session_id, paths, output, mode, effect):
    targets = files_for(output, mode)
    if not targets or len(set(paths)) < 2:
        return []
    with _lock:
        missing = [target for target in targets if not target.exists()]
        if missing and output.is_file():
            try:
                render(paths, missing, effect)
            except Exception:
                logging.exception("Pembuatan animasi gagal")
        if not output.exists():
            for target in targets:
                target.unlink(missing_ok=True)
            return []
        done = [target for target in targets if target.is_file()]
        update_session_log(session_id, {"motion": [p.name for p in done],
                                        "motion_failed": len(done) < len(targets)})
        return done


def start(session_id, paths, output, mode, effect):
    if mode == "off" or len(set(paths)) < 2:
        return
    try:
        threading.Thread(target=ensure, args=(session_id, paths, output, mode, effect),
                         name="PoseLoop", daemon=True).start()
    except RuntimeError:
        logging.exception("Animasi tidak dapat dimulai")
