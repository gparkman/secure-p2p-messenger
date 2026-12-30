import unittest

from secure_p2p.window.icons import LUCIDE_NAMES, draw_icon


class IconsTest(unittest.TestCase):
    def test_every_icon_loads_at_the_right_size_and_is_not_blank(self):
        self.assertEqual(set(LUCIDE_NAMES), {"attach", "remove", "download"})
        pictures = set()
        for name in LUCIDE_NAMES:
            for size in (16, 40):
                with self.subTest(name=name, size=size):
                    icon = draw_icon(name, size)
                    self.assertEqual((icon.mode, icon.size), ("RGBA", (size, size)))
                    lightest, darkest = icon.getchannel("A").getextrema()
                    self.assertEqual(lightest, 0)
                    self.assertGreater(darkest, 200)
                    pictures.add(icon.tobytes())
        self.assertEqual(len(pictures), 6, "two icons look the same")


if __name__ == "__main__":
    unittest.main()
