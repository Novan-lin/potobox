"""End-to-end API and image compositing tests for PhotoBox Studio Kiosk."""

from __future__ import annotations

import unittest
from pathlib import Path
from PIL import Image

from app import app
from services.config_service import CAPTURES_DIR, OUTPUTS_DIR, PREVIEWS_DIR, load_settings, save_settings
from services.print_service import prepare_4r_print_sheet


class PhotoBoxTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_settings = load_settings()
        save_settings({
            "camera_mode": "MOCK",
            "print_simulation": True,
            "printer_name": "SIMULATION",
            "gdrive_enabled": False,
        })
        self.client = app.test_client()

    def tearDown(self) -> None:
        save_settings(self._orig_settings)

    def test_pages_and_health(self) -> None:
        res_home = self.client.get("/")
        self.assertEqual(res_home.status_code, 200)
        self.assertIn(b"PhotoBox Studio Kiosk", res_home.data)

        res_admin = self.client.get("/admin")
        self.assertEqual(res_admin.status_code, 200)
        self.assertIn(b"Studio Admin Control Center", res_admin.data)

        res_health = self.client.get("/api/health")
        self.assertEqual(res_health.status_code, 200)
        data = res_health.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["camera"]["mode"], "MOCK")

    def test_full_session_capture_filter_and_print(self) -> None:
        # 1. Start session via Manual trigger
        res_trig = self.client.post("/api/trigger/validate", json={"method": "MANUAL"})
        self.assertEqual(res_trig.status_code, 200)
        session_id = res_trig.get_json()["session_id"]

        # 2. Capture 3 mock photos
        filenames = []
        for idx in range(1, 4):
            res_cap = self.client.post(
                "/api/camera/capture",
                json={"session_id": session_id, "shot_index": idx},
            )
            self.assertEqual(res_cap.status_code, 200)
            fname = res_cap.get_json()["filename"]
            self.assertTrue((CAPTURES_DIR / fname).exists())
            filenames.append(fname)

        # 3. Generate filtered preview
        res_prev = self.client.post(
            "/api/preview/filter",
            json={"filename": filenames[0], "filter": "fresh_green"},
        )
        self.assertEqual(res_prev.status_code, 200)
        prev_url = res_prev.get_json()["url"]
        self.assertTrue((PREVIEWS_DIR / Path(prev_url).name).exists())

        # 4. Compose 300 DPI print output
        res_print = self.client.post(
            "/api/print",
            json={
                "session_id": session_id,
                "frame_id": "strip_1x3_green",
                "photos": filenames,
                "filter": "fresh_green",
                "copies": 1,
            },
        )
        self.assertEqual(res_print.status_code, 200)
        pdata = res_print.get_json()
        self.assertTrue(pdata["ok"])
        self.assertEqual(pdata["print"]["status"], "simulated")

        out_path = OUTPUTS_DIR / pdata["output_file"]
        self.assertTrue(out_path.exists())
        with Image.open(out_path) as out_img:
            self.assertEqual(out_img.size, (600, 1800))

    def test_admin_login_and_reprint(self) -> None:
        res_bad = self.client.post("/api/admin/login", json={"pin": "0000"})
        self.assertEqual(res_bad.status_code, 401)

        res_ok = self.client.post("/api/admin/login", json={"pin": "1234"})
        self.assertEqual(res_ok.status_code, 200)

        res_reprint = self.client.post("/api/admin/reprint")
        self.assertIn(res_reprint.status_code, (200, 404))

    def test_devices_and_history_endpoints(self) -> None:
        res_dev = self.client.get("/api/admin/devices")
        self.assertEqual(res_dev.status_code, 200)
        dev_data = res_dev.get_json()
        self.assertTrue(dev_data["ok"])
        self.assertIn("cameras", dev_data)
        self.assertIn("printers", dev_data)
        self.assertIn("serial_ports", dev_data)

        res_hist = self.client.get("/api/admin/history")
        self.assertEqual(res_hist.status_code, 200)
        self.assertTrue(res_hist.get_json()["ok"])

    def test_4r_strip_tiling(self) -> None:
        strip = Image.new("RGB", (600, 1800), (34, 197, 94))
        sheet = prepare_4r_print_sheet(strip)
        self.assertGreater(sheet.size[0], 1200)
        self.assertEqual(sheet.size[1], 1800)

        collage = Image.new("RGB", (1200, 1800), (255, 255, 255))
        sheet_4r = prepare_4r_print_sheet(collage)
        self.assertEqual(sheet_4r.size, (1200, 1800))

    def test_gdrive_status_and_qr_endpoint(self) -> None:
        from services.gdrive_service import _generate_qr_png, CREDENTIALS_PATH

        res = self.client.get("/api/admin/gdrive/status")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["has_credentials"], CREDENTIALS_PATH.exists())

        qr_test = OUTPUTS_DIR / "QR_TEST_UNIT.png"
        _generate_qr_png("https://drive.google.com/drive/folders/test123", qr_test)
        self.assertTrue(qr_test.exists())
        qr_test.unlink(missing_ok=True)

        res_qr = self.client.get("/api/session/SES-UNIT/qr")
        self.assertEqual(res_qr.status_code, 200)
        self.assertTrue(res_qr.get_json()["ok"])

    def test_voucher_universal_and_one_time(self) -> None:
        # 1. Universal code works repeatedly
        res_uni1 = self.client.post("/api/voucher/validate", json={"code": "ombra#123", "session_id": "S1"})
        self.assertEqual(res_uni1.status_code, 200)
        self.assertEqual(res_uni1.get_json()["type"], "UNIVERSAL")

        res_uni2 = self.client.post("/api/voucher/validate", json={"code": "OMBRA#123", "session_id": "S2"})
        self.assertEqual(res_uni2.status_code, 200)

        # 2. Invalid code fails
        res_bad = self.client.post("/api/voucher/validate", json={"code": "INVALID99", "session_id": "S3"})
        self.assertEqual(res_bad.status_code, 403)

        # 3. 100 one-time vouchers exist and one can be redeemed once only
        res_list = self.client.get("/api/admin/vouchers")
        self.assertEqual(res_list.status_code, 200)
        vouchers = res_list.get_json()["vouchers"]
        self.assertGreaterEqual(len(vouchers), 100)
        unused = next(v["code"] for v in vouchers if not v["used"])

        res_ok = self.client.post("/api/voucher/validate", json={"code": unused, "session_id": "S4"})
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.get_json()["type"], "ONE_TIME")

        # Second attempt with same one-time code must fail
        res_reuse = self.client.post("/api/voucher/validate", json={"code": unused, "session_id": "S5"})
        self.assertEqual(res_reuse.status_code, 403)

        # Restore unused state in vouchers.json for clean workspace
        from services.voucher_service import _load_vouchers, _save_vouchers
        all_v = _load_vouchers()
        for v in all_v:
            if v["code"] == unused:
                v["used"] = False
                v["used_at"] = None
                v["session_id"] = None
        _save_vouchers(all_v)


if __name__ == "__main__":
    unittest.main()
