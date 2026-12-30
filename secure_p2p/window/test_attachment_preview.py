import unittest
from io import BytesIO

from PIL import Image

from secure_p2p.window.attachment_preview import THUMBNAIL_SIZE, format_size, load_thumbnail, shorten_name


def encode_png(width: int, height: int) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), (0, 128, 128)).save(buffer, "PNG")
    return buffer.getvalue()


class LoadThumbnailTest(unittest.TestCase):
    def test_shrinks_an_image_to_fit_the_thumbnail(self):
        thumbnail = load_thumbnail(BytesIO(encode_png(300, 150)))
        self.assertLessEqual(thumbnail.width, THUMBNAIL_SIZE[0])
        self.assertLessEqual(thumbnail.height, THUMBNAIL_SIZE[1])
        self.assertEqual(thumbnail.width, 2 * thumbnail.height)

    def test_returns_none_for_bytes_that_are_not_an_image(self):
        corrupt_files = {
            "truncated png header": b"\x89PNG\r\n\x1a\n\x00\x00\x00\x02IHDR" + bytes(6),
            "text named like an image": b"just some notes",
            "empty file": b"",
            "png cut short": encode_png(40, 40)[:60],
        }
        for description, image_bytes in corrupt_files.items():
            with self.subTest(description):
                self.assertIsNone(load_thumbnail(BytesIO(image_bytes)))


class FormatSizeTest(unittest.TestCase):
    def test_picks_the_unit_a_person_would(self):
        for byte_count, expected in (
            (0, "0 bytes"),
            (1023, "1023 bytes"),
            (1024, "1 KB"),
            (86_016, "84 KB"),
            (1_048_576, "1.0 MB"),
            (1_572_864, "1.5 MB"),
        ):
            with self.subTest(byte_count=byte_count):
                self.assertEqual(format_size(byte_count), expected)


class ShortenNameTest(unittest.TestCase):
    def test_a_long_name_keeps_its_start_and_extension(self):
        self.assertEqual(shorten_name("notes.txt"), "notes.txt")
        self.assertEqual(shorten_name("x" * 46 + ".pdf"), "x" * 46 + ".pdf")
        self.assertEqual(shorten_name("x" * 47 + ".pdf"), "x" * 25 + "..." + "x" * 21 + ".pdf")


if __name__ == "__main__":
    unittest.main()
