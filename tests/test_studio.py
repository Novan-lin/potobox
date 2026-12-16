"""Offline business reporting, tethering and media regression checks."""
from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import cv2
from PIL import Image

import app
from services import camera_service, config_service, gdrive_service, motion, studio
from services.image_service import apply_filter


class StudioTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        db = patch.object(studio, "DB", self.root / "studio.sqlite3")
        db.start()
        self.addCleanup(db.stop)

    def test_drive_defaults_and_qr_duration(self):
        with patch.object(config_service, "SETTINGS_PATH", self.root / "settings.json"):
            client = app.app.test_client()
            self.assertEqual(config_service.load_settings()["motion_mode"], "both")
            for seconds in (0, 301, 6.5, True):
                self.assertEqual(client.post("/api/admin/settings", json={"qr_display_seconds": seconds}).status_code, 400)
            with patch.object(app, "release_webcam"):
                response = client.post("/api/admin/settings", json={"motion_mode": "off", "qr_display_seconds": 45})
            self.assertTrue(response.json["ok"])
            settings = client.get("/api/config").json["settings"]
            self.assertEqual(settings["qr_display_seconds"], 45)
            self.assertEqual(settings["print_reset_seconds"], 8)
            self.assertEqual(config_service.load_settings()["motion_mode"], "off")

    def test_daily_ledger_and_stock(self):
        initial = studio.report()["settings"]
        self.assertIsNone(initial["paper"])
        cfg = studio.configure(dict(initial, price=35000, extra=10000, paper=8, ink=3))
        day = date(2026, 1, 2)
        studio.record_print({"status": "simulated", "copies": 5}, "session", day)
        studio.record_print({"status": "printed", "copies": 2}, "session", day)
        studio.record_print({"status": "printed", "copies": 1}, "reprint", day)
        studio.record_print({"status": "printed", "copies": 1}, "test", day)
        with self.assertRaises(ValueError):
            studio.configure(cfg)
        fresh = studio.report()["settings"]
        self.assertEqual((fresh["paper"], fresh["ink"]), (4, 0))
        studio.configure(dict(fresh, price=50000))
        studio.record_print({"status": "printed", "copies": 1}, "session", date(2026, 1, 4))
        studio.record_print({"status": "printed", "copies": 1}, "session", date(2026, 2, 1))
        rows = studio.report("2026-01-03")["days"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1], dict(day="2026-01-02", sessions=1, sheets=4, revenue=45000))
        self.assertEqual(rows[0]["revenue"], 50000)

    def test_report_requires_admin_and_rejects_invalid_stock(self):
        client = app.app.test_client()
        self.assertEqual(client.get("/api/admin/studio").status_code, 401)
        with patch.object(app, "_valid_admin_pin", return_value=True):
            client.post("/api/admin/login", json={"pin": "test", "studio": True})
        config = client.get("/api/admin/studio").json["settings"]
        self.assertEqual(client.post("/api/admin/studio", json=dict(config, ink=-1)).status_code, 400)
        self.assertTrue(client.post("/api/admin/studio", json=dict(config, price=30000)).json["ok"])
        with client.get("/"):
            pass
        self.assertEqual(client.get("/api/admin/studio").status_code, 401)

    def test_db_failure_does_not_fail_print(self):
        with patch.object(studio, "database", side_effect=OSError()), self.assertLogs(level="ERROR"):
            studio.record_print({"status": "printed", "copies": 1}, "session")

    def test_tethered_transfer_is_complete_and_not_recompressed(self):
        content = BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (1600, 900), "green").save(content, "JPEG", exif=exif)
        photo = self.root / "IMG001.jpg"
        (self.root / "old.jpg").write_bytes(content.getvalue())

        def send(url, **kwargs):
            if url.endswith("CMD=Capture"):
                photo.write_bytes(content.getvalue()[:100])
            return Mock()

        def complete(_):
            if photo.stat().st_size == 100:
                photo.write_bytes(content.getvalue())

        with patch.object(camera_service, "CAPTURES_DIR", self.root), \
                patch.object(camera_service.requests, "get", side_effect=send), \
                patch.object(camera_service.time, "sleep", side_effect=complete):
            path = camera_service.capture_photo({"camera_mode": "DIGICAMCONTROL"}, "A", 1)
        self.assertTrue(path.name.startswith("DSLR_"))
        self.assertEqual(path.read_bytes(), content.getvalue())
        with Image.open(path) as image:
            self.assertEqual(apply_filter(image, "original").size, (900, 1600))

    def test_motion_files_and_drive_attachments(self):
        output = self.root / "out.jpg"
        Image.new("RGB", (60, 80)).save(output)
        poses = []
        for color in ["red", "green", "blue"]:
            path = self.root / (color + ".jpg")
            Image.new("RGB", (320, 240), color).save(path)
            poses.append(path)
        self.assertEqual(motion.ensure("A", poses[:1], output, "both", "bw"), [])
        self.assertEqual(motion.ensure("A", poses, output, "off", "bw"), [])
        with patch.object(motion, "update_session_log"):
            gif, mp4 = motion.ensure("A", poses, output, "both", "original")
        with Image.open(gif) as image:
            self.assertEqual(image.n_frames, 3)
        video = cv2.VideoCapture(str(mp4))
        try:
            self.assertEqual(int(video.get(cv2.CAP_PROP_FRAME_COUNT)), 60)
            values = []
            for i in range(20):
                ok, frame = video.read()
                self.assertTrue(ok)
                if i % 5 == 0:
                    values.append(frame[0, 0].argmax())
            self.assertEqual(values, [2, 1, 0, 1])
        finally:
            video.release()

        drive = Mock()
        drive.files.return_value.get.return_value.execute.return_value = {"webViewLink": "https://example.org"}
        with patch.object(gdrive_service, "_load_credentials", return_value=Mock()), \
                patch("googleapiclient.discovery.build", return_value=drive), \
                patch.object(gdrive_service, "_get_or_create_folder", return_value="folder"), \
                patch.object(gdrive_service, "OUTPUTS_DIR", self.root), \
                patch.object(gdrive_service, "update_session_log"), patch.object(motion, "update_session_log"), \
                patch.dict(gdrive_service._SESSION_QR_CACHE):
            self.assertTrue(gdrive_service._upload_worker("A", "x", "y", output, poses, motion_mode="both"))
            qr = gdrive_service.get_session_qr_status("A")
            self.assertEqual(qr["drive_motion"], ["GIF", "MP4"])
            self.assertTrue(qr["ready"])
        calls = drive.files.return_value.create.call_args_list
        self.assertEqual([c.kwargs["body"]["name"] for c in calls[:3]], [output.name, gif.name, mp4.name])
