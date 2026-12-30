import unittest

from secure_p2p.window.icons import GRID_UNITS, LUCIDE_NAMES, PIXELS_PER_UNIT, draw_icon, draw_sound_bars


class IconsTest(unittest.TestCase):
    def test_every_icon_loads_at_the_right_size_and_is_not_blank(self):
        self.assertEqual(set(LUCIDE_NAMES), {"attach", "remove", "record", "play", "download"})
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
        self.assertEqual(len(pictures), 10, "two icons look the same")


class SoundBarsTest(unittest.TestCase):
    def test_a_louder_moment_draws_a_taller_bar(self):
        full_size = GRID_UNITS * PIXELS_PER_UNIT
        bars = draw_sound_bars([0.0, 0.25, 1.0], full_size)
        self.assertEqual(bars.size, (304, 384))
        boxes = [bars.crop((left, 0, left + 128, full_size)).getchannel("A").getbbox() for left in (0, 128, 256)]
        self.assertEqual(boxes, [(0, 144, 49, 241), (0, 72, 49, 313), (0, 0, 48, 384)])
        self.assertEqual(draw_sound_bars([0.5] * 7, 16).size, (34, 16))


if __name__ == "__main__":
    unittest.main()
