"""Frame management tests. Never access a physical printer or write kiosk settings."""

import base64
import json
import unittest
from copy import deepcopy
from io import BytesIO
from unittest.mock import patch

from PIL import Image

import app
from services.print_service import fit_print_sheet


class FrameProofTest(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()

    def draft(self, size=(600, 1800)):
        image = BytesIO()
        Image.new("RGB", size, "green").save(image, "PNG")
        image.seek(0)
        return {
            "file": (image, "draft.png"),
            "slots": json.dumps([dict(x=25, y=25, w=200, h=200)]),
            "auto_cutout": "true",
        }

    @patch("app.save_frames_config")
    @patch("app.print_image")
    def test_preview_only(self, printer, save):
        for size, doubled, ppi in [
            ((600, 1800), True, 320), ((1200, 1800), False, 312),
            ((900, 1350), False, 234), ((600, 900), False, 156),
        ]:
            result = self.client.post("/api/admin/frames/preview", data=self.draft(size)).get_json()
            self.assertEqual(result["doubled"], doubled)
            self.assertEqual(result["ppi"], ppi)
            with Image.open(BytesIO(base64.b64decode(result["image"]))) as paper:
                self.assertEqual(paper.size, (600, 900))
                self.assertEqual(paper.getpixel((0, 0)), (255, 255, 255))
        printer.assert_not_called()
        save.assert_not_called()

    def test_landscape_rotation(self):
        image, scale, x, y = fit_print_sheet(Image.new("RGB", (1800, 1200)), 1200, 1800)
        self.assertEqual(image.size, (1200, 1800))
        self.assertEqual((scale, x, y), (0.96, 24, 36))

    @patch("app.print_image", return_value={"status": "simulated"})
    def test_single_print_requires_confirmation(self, printer):
        endpoint = "/api/admin/frames/test-print"
        self.assertEqual(self.client.post(endpoint, data=self.draft()).status_code, 400)
        self.assertEqual(self.client.post(endpoint, data=dict(self.draft((100, 100)), confirm="true")).status_code, 400)
        printer.assert_not_called()
        result = self.client.post(endpoint, data=dict(self.draft(), confirm="true"))
        self.assertEqual(result.get_json()["status"], "simulated")
        printer.assert_called_once()
        self.assertEqual(printer.call_args.kwargs["copies"], 1)
        self.assertFalse(printer.call_args.args[0].exists())

    @patch("app.save_frames_config")
    def test_rename_changes_only_display_name(self, save):
        frames = app.load_frames_config()
        expected = deepcopy(frames)
        expected[0]["name"] = "Ombra Spring"
        endpoint = "/api/admin/frames/" + frames[0]["id"]
        with patch("app.load_frames_config", return_value=frames):
            for bad in ("  ", "A" * 81, None):
                self.assertEqual(self.client.patch(endpoint, json={"name": bad}).status_code, 400)
            save.assert_not_called()
            result = self.client.patch(endpoint, json={"name": " Ombra Spring "})
        self.assertEqual(result.get_json()["frames"], expected)
        save.assert_called_once_with(expected)
