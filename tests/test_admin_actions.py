"""Exercise admin actions with isolated voucher and history files."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import app
from services import config_service as config, voucher_service as vouchers


class AdminActionsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for obj, attr, name in [(config, "SESSIONS_LOG_PATH", "sessions.json"),
                                (vouchers, "VOUCHERS_PATH", "vouchers.json")]:
            replacement = patch.object(obj, attr, self.root / name)
            replacement.start()
            self.addCleanup(replacement.stop)
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session["studio"] = True
        self.codes = [{"code": "ONE"}, {"code": "USED", "used": True}, {"code": "TWO"}]
        vouchers._save_vouchers(self.codes)

    def test_browser_download(self):
        for method in (self.client.get, self.client.post):
            response = method("/api/admin/vouchers/export")
            self.assertEqual(response.data, b"ONE\r\nTWO")
            self.assertIn("vouchers_tersedia.txt", response.headers["Content-Disposition"])
        self.assertEqual(vouchers._load_vouchers(), self.codes)
        vouchers._save_vouchers([])
        self.assertEqual(self.client.post("/api/admin/vouchers/export").status_code, 409)
        self.assertEqual(vouchers._load_vouchers(), [])

    def test_desktop_save_and_cancel(self):
        window = Mock()
        target = self.root / "available.txt"
        for module, selection in [(SimpleNamespace(SAVE_DIALOG=3), str(target)),
                                  (SimpleNamespace(FileDialog=SimpleNamespace(SAVE=3)), [str(target)])]:
            with patch.dict(app.config, NATIVE_WINDOW=window), patch.dict(sys.modules, webview=module):
                window.create_file_dialog.return_value = None
                self.assertTrue(self.client.post("/api/admin/vouchers/export").json["cancelled"])
                self.assertFalse(target.exists())
                window.create_file_dialog.return_value = selection
                self.assertEqual(self.client.post("/api/admin/vouchers/export").json["count"], 2)
                self.assertEqual(target.read_bytes(), b"ONE\r\nTWO")
                target.unlink()

    def test_clear_only_confirmed_list(self):
        config.append_session_log({"session_id": "one"})
        url = "/api/admin/history"
        request = {"ids": ["one"], "confirm": True}
        self.assertEqual(app.test_client().delete(url, json=request).status_code, 401)
        self.assertEqual(self.client.delete(url, json={"ids": ["one"]}).status_code, 400)
        output = self.root / "photo.jpg"
        output.write_bytes(b"photo")
        config.append_session_log({"session_id": "two", "output_file": output.name})
        self.assertEqual(self.client.delete(url, json=request).status_code, 409)
        self.assertEqual(len(config.load_sessions_log()), 2)
        request["ids"] = ["two", "one"]
        self.assertEqual(self.client.delete(url, json=request).json["deleted"], 2)
        self.assertEqual(self.client.get(url).json["sessions"], [])
        self.assertEqual(output.read_bytes(), b"photo")
        self.assertEqual(vouchers._load_vouchers(), self.codes)
