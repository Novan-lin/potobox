"""Offline checks for high-resolution Drive exports and print isolation."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from services import gdrive_service as drive
from services.image_service import compose_print_image, render_drive_image


class PhotoQualityTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.frame = {"width": 100, "height": 150, "slots": [
            {"x": 10, "y": 10, "w": 80, "h": 60},
            {"x": 10, "y": 80, "w": 80, "h": 60},
        ]}
        self.overlay = self.directory / "overlay.png"
        Image.new("RGBA", (100, 150), (0, 0, 0, 0)).save(self.overlay)
        self.photos = [self.directory / "one.jpg", self.directory / "two.jpg"]
        for path, color in zip(self.photos, ("red", "blue")):
            Image.new("RGB", (640, 480), color).save(path)
        self.output = self.directory / "print.jpg"
        compose_print_image(self.frame, self.overlay, self.photos, "original", self.output)

    def render(self):
        return render_drive_image(self.frame, self.overlay, self.photos, "original")

    def test_scaled_slots_and_filter(self):
        buffer, size = render_drive_image(self.frame, self.overlay, self.photos, "bw")
        self.assertEqual(size, (300, 450))
        with Image.open(buffer) as result:
            self.assertEqual(result.size, size)
            self.assertEqual(result.getpixel((5, 5)), (255, 255, 255))
            top = result.getpixel((150, 120))
            self.assertEqual(top[0], top[1])
            self.assertGreater(top[0], result.getpixel((150, 330))[0])
        with Image.open(self.output) as original:
            self.assertEqual(original.size, (100, 150))
            self.assertEqual(original.info["dpi"], (300, 300))

    def test_smallest_slot_source_limits_scale(self):
        Image.new("RGB", (320, 90), "green").save(self.photos[1])
        self.assertEqual(self.render()[1], (150, 225))
        Image.new("RGB", (80, 60), "green").save(self.photos[1])
        self.assertIsNone(self.render())

    def upload(self, renderer):
        service = Mock()
        service.files.return_value.get.return_value.execute.return_value = {"webViewLink": "https://example.org"}
        with patch.object(drive, "_load_credentials", return_value=Mock()), \
             patch("googleapiclient.discovery.build", return_value=service), \
             patch.object(drive, "_get_or_create_folder", return_value="folder"), \
             patch.object(drive, "OUTPUTS_DIR", self.directory), \
             patch.object(drive, "update_session_log"), patch.dict(drive._SESSION_QR_CACHE):
            drive._upload_worker("test", "test", "test", self.output, self.photos, renderer)
            self.assertTrue(drive.get_session_qr_status("test")["ready"])
        uploads = []
        for call in service.files.return_value.create.call_args_list:
            media = call.kwargs["media_body"]
            uploads.append(media.getbytes(0, media.size()))
        return uploads

    def test_drive_uses_new_composite_and_original_files(self):
        print_bytes = self.output.read_bytes()
        composite, *raw = self.upload(self.render)
        with Image.open(BytesIO(composite)) as image:
            self.assertEqual(image.size, (300, 450))
        self.assertEqual(raw, [path.read_bytes() for path in self.photos])
        self.assertEqual(self.output.read_bytes(), print_bytes)

    def test_disabled_or_failed_render_keeps_original_upload(self):
        self.assertEqual(self.upload(None)[0], self.output.read_bytes())
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.upload(Mock(side_effect=OSError()))[0], self.output.read_bytes())
