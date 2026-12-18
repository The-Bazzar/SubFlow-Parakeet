"""Unit tests for #6 YouTube 4:3 letterbox thumbnail black-bar auto-crop."""

from __future__ import annotations

import pathlib
import tempfile
import unittest

from subtitle_translation.stages import trim_letterbox_thumbnail


class ThumbnailLetterboxCropTests(unittest.TestCase):
    def test_crops_4_3_letterboxed_thumbnail_and_preserves_full_4_3_and_16_9(self) -> None:
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)

            # 1. 4:3 (480x360) with pure black top/bottom 45px letterbox bars -> cropped to 480x270 (16:9)
            letterboxed = root / "letterbox.png"
            img1 = Image.new("RGB", (480, 360), (0, 0, 0))
            center = Image.new("RGB", (480, 270), (180, 120, 90))
            img1.paste(center, (0, 45))
            img1.save(letterboxed, format="PNG")

            self.assertTrue(trim_letterbox_thumbnail(letterboxed))
            with Image.open(letterboxed) as out1:
                self.assertEqual(out1.size, (480, 270))

            # 2. Full-frame 4:3 content (no black bars) -> untouched
            full_4_3 = root / "full_4_3.png"
            Image.new("RGB", (480, 360), (80, 140, 200)).save(full_4_3, format="PNG")
            self.assertFalse(trim_letterbox_thumbnail(full_4_3))
            with Image.open(full_4_3) as out2:
                self.assertEqual(out2.size, (480, 360))

            # 3. Native 16:9 thumbnail -> untouched
            native_16_9 = root / "native_16_9.png"
            Image.new("RGB", (640, 360), (0, 0, 0)).save(native_16_9, format="PNG")
            self.assertFalse(trim_letterbox_thumbnail(native_16_9))
            with Image.open(native_16_9) as out3:
                self.assertEqual(out3.size, (640, 360))

            # 4. Wholly black 4:3 art cover -> NOT blindly cropped
            all_black = root / "all_black.png"
            Image.new("RGB", (480, 360), (0, 0, 0)).save(all_black, format="PNG")
            self.assertFalse(trim_letterbox_thumbnail(all_black))
            with Image.open(all_black) as out4:
                self.assertEqual(out4.size, (480, 360))


if __name__ == "__main__":
    unittest.main()
