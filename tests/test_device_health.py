"""Device status checks without requiring Windows hardware."""

import unittest
from unittest.mock import Mock, patch

from services import print_service
from services.camera_service import check_camera_health
from services.device_service import printer_status


class DeviceHealthTest(unittest.TestCase):
    def test_webcam_settings_alone_do_not_prove_live_video(self):
        health = check_camera_health({"camera_mode": "WEBCAM", "webcam_label": "USB Camera"})
        self.assertFalse(health["ok"])

    def test_queue_without_errors_needs_confirmed_usb_connection(self):
        info = {"Status": 0, "pPortName": "USB001"}
        for present in (False, None, True):
            with self.subTest(present=present), patch(
                "services.device_service.usb_printer_present", return_value=present
            ) as probe:
                self.assertEqual(printer_status(info)["ok"], present is True)
                probe.assert_called_once_with("USB001")

    def test_offline_or_error_overrides_connected_usb(self):
        for status, attributes in [(0x80, 0), (0, 0x400), (0x10, 0), (None, 0)]:
            with self.subTest(status=status, attributes=attributes), patch(
                "services.device_service.usb_printer_present", return_value=True
            ):
                self.assertFalse(printer_status({"Status": status, "Attributes": attributes})["ok"])

    def test_virtual_or_unverified_port_does_not_report_ready(self):
        for port in ("FILE:", "WSD-123", "", None):
            self.assertFalse(printer_status({"Status": 0, "pPortName": port})["ok"])

    def test_failed_query_closes_printer_handle(self):
        spooler = Mock()
        spooler.GetPrinter.side_effect = OSError("unavailable")
        with patch.object(print_service, "HAS_WIN32", True), patch.object(
            print_service, "win32print", spooler, create=True
        ):
            result = print_service.check_printer_health({"printer_name": "Test", "print_simulation": False})
        self.assertFalse(result["ok"])
        spooler.ClosePrinter.assert_called_once_with(spooler.OpenPrinter.return_value)

    def test_simulation_is_explicit(self):
        health = print_service.check_printer_health({"print_simulation": True})
        self.assertEqual(health["mode"], "SIMULATION")
        self.assertIn("Simulasi", health["message"])
