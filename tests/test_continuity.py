"""Offline interruption scenarios for the single-kiosk workflow."""
import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import app
from services import gdrive_service as drive, recovery


class ContinuityTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.client = app.app.test_client()
        self.start(patch.multiple(recovery, _FILE=self.root / "active.json", CAPTURES_DIR=self.root))
        self.start(patch.multiple(drive, _QUEUE=self.root / "queue", CAPTURES_DIR=self.root,
                                  OUTPUTS_DIR=self.root, TOKEN_PATH=self.root / "setup",
                                  CREDENTIALS_PATH=self.root / "setup"))
        self.start(patch.object(drive, "update_session_log"))
        self.start(patch.object(drive, "start_queue"))
        self.start(patch.dict(drive._SESSION_QR_CACHE, clear=True))

    def start(self, mock):
        mock.start()
        self.addCleanup(mock.stop)

    def test_pin_and_session_lifecycle(self):
        with patch.object(app, "load_settings", return_value={"admin_pin": "9876"}):
            recovery.record("A", begin=True)
            (self.root / "pose.jpg").touch()
            recovery.record("A", shot=(1, "pose.jpg"))
            self.client.post("/api/session/checkpoint", json={"session_id": "A", "edit": {"copies": 2}})
            self.assertEqual(self.client.get("/api/recovery").json, {"available": True})
            self.assertEqual(self.client.post("/api/recovery", json={"pin": "wrong"}).status_code, 401)
            saved = self.client.post("/api/recovery", json={"pin": "9876"}).json
            self.assertEqual(saved["photos"], ["pose.jpg"])
            self.assertEqual(saved["edit"]["copies"], 2)
            recovery.record("B", begin=True)
            recovery.record("A", shot=(2, "old.jpg"))
            self.assertEqual(recovery.available()["photos"], [])
            recovery.record("B", finish=True)
            self.assertFalse(recovery.available())

    def test_cancelled_voucher_keeps_previous_paid_session(self):
        recovery.record("paid", begin=True)
        settings = {"voucher_required": True, "universal_voucher_code": "teststart"}
        with patch.object(app, "load_settings", return_value=settings), patch.object(app, "archive_old_captures") as archive:
            sid = self.client.post("/api/trigger/validate", json={"method": "MANUAL"}).json["session_id"]
            archive.assert_not_called()
            self.assertEqual(recovery.current()["session_id"], "paid")
            self.client.post("/api/voucher/validate", json={"session_id": sid, "code": "teststart"})
            archive.assert_called_once()
            self.assertEqual(recovery.current()["session_id"], sid)

    def test_expiry_and_missing_photo(self):
        recovery.record("A", begin=True)
        with patch.object(recovery.time, "time", return_value=time.time() + recovery.TTL + 1):
            self.assertFalse(recovery.available())
        recovery.record("A", shot=(1, "missing.jpg"))
        self.assertFalse(recovery.available())

    def enqueue(self):
        self.out = self.root / "print.jpg"
        self.raw = self.root / "raw.jpg"
        self.out.write_bytes(b"output")
        self.raw.write_bytes(b"original")
        return drive.start_background_upload("A", "studio", "root", self.out,
                                             [self.raw, self.raw], None, "original")

    def test_drive_not_configured(self):
        self.assertFalse(self.enqueue())
        self.assertFalse(drive._QUEUE.exists())

    def test_motion_upload_retry_keeps_qr_and_skips_existing_files(self):
        output = self.root / "print.jpg"
        gif = output.with_suffix(".gif")
        mp4 = output.with_suffix(".mp4")
        for path in (output, gif, mp4):
            path.write_bytes(b"test")
        service = Mock()
        files = service.files.return_value
        files.get.return_value.execute.return_value = {"webViewLink": "https://example.org"}
        files.create.return_value.execute.side_effect = [{}, OSError("offline"), {}, {}]
        files.list.return_value.execute.return_value = {"files": [{"name": output.name}, {"name": mp4.name}]}
        service.permissions.return_value.list.return_value.execute.return_value = {
            "permissions": [{"type": "anyone"}]
        }
        with patch.object(drive, "_load_credentials", return_value=Mock()), \
                patch("googleapiclient.discovery.build", return_value=service), \
                patch.object(drive, "_get_or_create_folder", return_value="folder"), \
                patch.object(drive.motion, "ensure", return_value=[gif, mp4]):
            with self.assertLogs(level="ERROR"):
                self.assertFalse(drive._upload_worker("A", "x", "y", output, [], motion_mode="both"))
            qr = drive.get_session_qr_status("A")
            self.assertTrue(qr["ready"])
            self.assertTrue(qr["motion_retry"])
            self.assertEqual(qr["drive_motion"], ["MP4"])
            self.assertTrue(drive._upload_worker("A", "x", "y", output, [], motion_mode="both", retry=True))
        self.assertEqual(drive.get_session_qr_status("A")["drive_motion"], ["GIF", "MP4"])
        self.assertEqual([c.kwargs["body"]["name"] for c in files.create.call_args_list],
                         [output.name, gif.name, mp4.name, gif.name])

    def test_partial_upload_survives_restart_and_archive(self):
        (self.root / "setup").touch()
        self.assertTrue(self.enqueue())
        path = next(drive._QUEUE.glob("*.json"))
        service = Mock()
        service.permissions.return_value.list.return_value.execute.return_value = {
            "permissions": [{"type": "anyone"}]
        }
        files = service.files.return_value
        files.get.return_value.execute.return_value = {"webViewLink": "https://example.org"}
        files.create.return_value.execute.side_effect = [{}, OSError("offline"), {}]
        files.list.return_value.execute.return_value = {"files": [{"name": self.out.name}]}
        settings = {"archive_retention_days": 30}
        with patch.object(drive, "_load_credentials", return_value=Mock()), \
                patch("googleapiclient.discovery.build", return_value=service), \
                patch.object(drive, "_get_or_create_folder", return_value="folder"):
            with self.assertLogs(level="ERROR"):
                drive._process(path, settings)
            self.assertTrue(drive.get_session_qr_status("A")["ready"])
            due = json.loads(path.read_text())["due"]
            self.assertGreater(due, time.time())
            drive._SESSION_QR_CACHE.clear()
            folder = self.root / "2026-07-01"
            folder.mkdir()
            self.raw.rename(folder / self.raw.name)
            self.raw.write_bytes(b"different customer")
            with patch.object(drive.time, "time", return_value=due + 1):
                drive._process(path, settings)
            self.assertFalse(path.exists())
            service.permissions.return_value.create.assert_called_once()
            calls = files.create.call_args_list
            self.assertEqual([c.kwargs["body"]["name"] for c in calls], ["print.jpg", "raw.jpg", "raw.jpg"])
            self.assertEqual(calls[-1].kwargs["media_body"].getbytes(0, 20), b"original")
            self.assertTrue(drive.get_session_qr_status("A")["ready"])
