"""The desktop and kiosk exit action must use the current Studio Admin PIN."""

import sys
import unittest
from unittest.mock import MagicMock, patch

import app


class ExitTest(unittest.TestCase):
    def test_only_current_pin_closes_native_window(self):
        for mode in ("--desktop", "--kiosk"):
            with self.subTest(mode=mode):
                webview = MagicMock()
                win = webview.create_window.return_value
                settings = {"admin_pin": "old"}
                with patch.dict(sys.modules, {"webview": webview}), \
                     patch.object(sys, "argv", ["app.py", mode, "--port", "5055"]), \
                     patch.object(app.threading, "Thread"), patch.object(app, "_wait_for_server"), \
                     patch.object(app.atexit, "register"), patch.object(app, "release_webcam"), \
                     patch.object(app, "load_settings", return_value=settings):
                    app.main()
                    exit_app = win.expose.call_args.args[0]
                    self.assertEqual(exit_app.__name__, "exit_app")
                    settings["admin_pin"] = "7aB#"
                    client = app.app.test_client()
                    for wrong in ("", "old", "7AB#"):
                        self.assertFalse(exit_app(wrong))
                        self.assertEqual(client.post("/api/admin/login", json={"pin": wrong}).status_code, 401)
                    win.destroy.assert_not_called()
                    self.assertEqual(client.post("/api/admin/login", json={"pin": "7aB#"}).status_code, 200)
                    self.assertTrue(exit_app("7aB#"))
                    win.destroy.assert_called_once_with()
