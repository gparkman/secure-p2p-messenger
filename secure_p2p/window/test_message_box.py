import tkinter as tk
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from secure_p2p.connection.protocol import Attachment
from secure_p2p.window.message_box import MessageBox
from secure_p2p.window.theme import Theme, px
from secure_p2p.window.window_test_support import HiddenWindowTest, find_all, is_shown, text_of


class MessageBoxTest(HiddenWindowTest):
    def setUp(self):
        super().setUp()
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.theme = Theme(self.root)
        self.calls = []
        self.box = MessageBox(
            self.root,
            self.theme,
            on_send=lambda: self.calls.append("send"),
            on_attach=lambda: self.calls.append("attach"),
            on_record=lambda: self.calls.append("record"),
        )
        self.box.frame.pack()
        self.typing_area = find_all(self.root, tk.Text)[0]
        self.handle_events()

    def shown_labels(self):
        return [text_of(label) for label in find_all(self.root, tk.Label) if is_shown(label)]

    def test_return_sends_and_shift_return_adds_a_line(self):
        self.assertTrue(self.press_return(self.typing_area, shift=True))
        self.assertEqual(self.calls, [])
        self.assertFalse(self.press_return(self.typing_area))
        self.assertEqual(self.calls, ["send"])

    def test_the_hint_shows_only_while_the_box_is_empty(self):
        for body in ("", "typed", "", " "):
            with self.subTest(body=body):
                self.box.text = body
                self.handle_events()
                self.assertEqual("Type a message..." in self.shown_labels(), body == "")

    def test_a_click_on_the_hint_reaches_the_box(self):
        hint = next(label for label in find_all(self.root, tk.Label) if text_of(label) == "Type a message...")
        self.assertEqual(hint.bind(), ("<Button-1>",))

    def test_the_box_is_three_lines_high(self):
        self.assertEqual(self.typing_area.cget("height"), 3)

    def test_text_is_returned_without_the_space_around_it(self):
        self.box.text = "\n  two\nlines  \n"
        self.assertEqual(self.box.text, "two\nlines")
        self.box.text = "replaced"
        self.assertEqual(self.box.text, "replaced")

    def test_the_buttons_attach_and_record(self):
        for icon, call in (("attach", "attach"), ("record", "record")):
            self.icon_buttons(self.theme.icons[icon])[0].invoke()
            self.assertEqual(self.calls.pop(), call)

    def test_an_attached_file_shows_its_name_and_size_until_it_is_removed(self):
        path = self.folder / "notes.txt"
        path.write_bytes(bytes(2048))
        self.box.stage(path)
        self.assertEqual(self.box.staged, path)
        self.assertIn("notes.txt, 2 KB", self.shown_labels())
        self.icon_buttons(self.theme.icons["remove"])[0].invoke()
        self.assertIsNone(self.box.staged)
        self.assertNotIn("notes.txt, 2 KB", self.shown_labels())

    def test_a_long_file_name_is_shortened(self):
        path = self.folder / ("a" * 100 + ".txt")
        path.write_bytes(bytes(10))
        self.box.stage(path)
        self.assertIn("a" * 25 + "..." + "a" * 21 + ".txt, 10 bytes", self.shown_labels())

    def test_a_voice_clip_shows_its_size(self):
        self.box.stage(Attachment.voice(bytes(3072)))
        self.assertIn("Voice recording, 3 KB", self.shown_labels())

    def test_only_a_picture_shows_a_small_preview(self):
        picture, tall, notes = self.folder / "photo.PNG", self.folder / "tall.png", self.folder / "notes.txt"
        Image.new("RGB", (400, 200)).save(picture)
        Image.new("RGB", (200, 400)).save(tall)
        notes.write_text("notes")
        broken = self.folder / "broken.png"
        broken.write_text("not a picture")
        for path, expected in ((picture, [(px(32), px(16))]), (notes, []), (tall, [(px(12), px(24))]), (broken, [])):
            with self.subTest(path=path.name):
                self.box.stage(path)
                shown = [label for label in find_all(self.box.frame, tk.Label) if label.winfo_manager()]
                images = [str(label.cget("image")) for label in shown if str(label.cget("image"))]
                sizes = [
                    (
                        self.root.tk.getint(self.root.tk.call("image", "width", image)),
                        self.root.tk.getint(self.root.tk.call("image", "height", image)),
                    )
                    for image in images
                ]
                self.assertEqual(sizes, expected)

    def test_the_microphone_turns_into_sound_bars_and_back(self):
        microphone = self.theme.icons["record"]
        self.box.show_sound_bars([0.1, 0.5, 1.0])
        self.assertEqual(self.icon_buttons(microphone), [])
        self.box.show_microphone()
        self.assertEqual(len(self.icon_buttons(microphone)), 1)


if __name__ == "__main__":
    unittest.main()
