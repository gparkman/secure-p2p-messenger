import gc
import tkinter as tk
import unittest
from io import BytesIO
from tkinter import ttk

from PIL import Image

from secure_p2p.connection.protocol import Attachment
from secure_p2p.window.chat_log import ChatLog
from secure_p2p.window.theme import Theme
from secure_p2p.window.window_test_support import HiddenWindowTest, find_all, text_of


class ChatLogTest(HiddenWindowTest):
    def setUp(self):
        super().setUp()
        self.theme = Theme(self.root)
        self.played, self.downloaded = [], []
        self.log = ChatLog(self.root, self.theme, on_play=self.played.append, on_download=self.downloaded.append)
        self.log.frame.pack(fill=tk.BOTH, expand=True)
        self.root.geometry("500x300")
        self.handle_events()
        self.text = find_all(self.root, tk.Text)[0]

    def lines(self):
        return self.text.get("1.0", tk.END).split("\n")[:-2]

    def color_of(self, shown):
        start = self.text.search(shown, "1.0")
        colors = [self.text.tag_cget(tag, "foreground") for tag in self.text.tag_names(start)]
        return next((color for color in colors if color), self.text.cget("foreground"))

    def test_a_message_shows_its_sender_text_and_ciphertext(self):
        self.log.add_status("Connected to 10.0.0.1")
        self.log.add_message("You", "hello ✓", b"\x01\xab")
        self.log.add_message("Host", "hi", b"\x02")
        self.assertEqual(
            self.lines(),
            ["Connected to 10.0.0.1", "[You]: hello ✓", "[CIPHERTEXT] 01ab", "[Host]: hi", "[CIPHERTEXT] 02"],
        )
        expected_colors = {
            "Connected to": "#808080",
            "[You]:": "#003366",
            "hello": "#000000",
            "[CIPHERTEXT]": "#808080",
            "[Host]:": "#8b0000",
        }
        for shown, color in expected_colors.items():
            with self.subTest(shown=shown):
                self.assertEqual(self.color_of(shown), color)

    def test_long_ciphertext_is_cut_after_1000_characters(self):
        self.log.add_message("You", "a", bytes(500))
        self.log.add_message("You", "b", bytes(501))
        self.assertEqual(self.lines()[1], f"[CIPHERTEXT] {'0' * 1000}")
        self.assertEqual(self.lines()[3], f"[CIPHERTEXT] {'0' * 1000}... (2 more hex characters)")

    def test_people_cannot_change_the_log(self):
        self.log.add_status("Not connected")
        self.text.insert(tk.END, "x")
        self.assertEqual(self.lines(), ["Not connected"])

    def test_the_latest_message_stays_in_view(self):
        for index in range(60):
            self.log.add_status(f"line {index}")
            self.handle_events()
        self.assertEqual(self.text.yview()[1], 1.0)
        self.assertGreater(self.text.yview()[0], 0.0)

    def test_a_long_message_is_unchanged_but_never_one_long_run(self):
        body = "".join(chr(ord("a") + index % 26) for index in range(1007))
        self.log.add_message("You", body, b"")
        self.assertEqual(self.lines()[0], f"[You]: {body}")
        changes = [index for kind, _, index in self.text.dump("1.0", "2.0", tag=True) if kind == "tagon"]
        changes += [index for kind, _, index in self.text.dump("1.0", "2.0", tag=True) if kind == "tagoff"]
        columns = sorted({int(index.split(".")[1]) for index in changes if index.startswith("1.")} | {len(body) + 7})
        longest = max(after - before for before, after in zip(columns, columns[1:], strict=False))
        self.assertLessEqual(longest, 200, "one long run can freeze the window for minutes")

    def test_the_latest_message_stays_in_view_when_the_log_shrinks(self):
        for index in range(100):
            self.log.add_status(f"{index}")
        self.text.yview_moveto(0)
        self.text.event_generate("<Configure>")
        self.assertEqual(self.text.yview()[1], 1.0)

    def shown_in_rows(self):
        """What each attachment row shows: its label, then the names of its icons."""
        names = {str(image): name for name, image in self.theme.icons.items()}
        shown = []
        for row in sorted(self.text.window_names(), key=lambda name: float(self.text.index(name))):
            row = self.root.nametowidget(row)
            labels = [text_of(label) for label in find_all(row, tk.Label) if text_of(label)]
            gc.collect()
            images = [str(label.cget("image")) for label in find_all(row, tk.Label) if str(label.cget("image"))]
            pictures = [image for image in images if self.root.tk.getint(self.root.tk.call("image", "width", image))]
            icons = [names[str(self.root.tk.splitlist(b.cget("image"))[0])] for b in find_all(row, ttk.Button)]
            shown.append((labels, len(pictures), icons))
        return shown

    def test_an_attachment_shows_what_can_be_done_with_it(self):
        picture = BytesIO()
        Image.new("RGB", (300, 150)).save(picture, "PNG")
        for attachment, expected in (
            (Attachment("notes.txt", bytes(10), caption="read this"), (["notes.txt, 10 bytes"], 0, ["download"])),
            (Attachment("a" * 100, b""), ([f"{'a' * 25}...{'a' * 25}, 0 bytes"], 0, ["download"])),
            (Attachment("pic.png", picture.getvalue()), None),
            (Attachment("broken.png", b"no"), (["broken.png, 2 bytes"], 0, ["download"])),
            (Attachment.voice(bytes(2048)), (["Voice recording, 2 KB"], 0, ["play", "download"])),
        ):
            with self.subTest(name=attachment.name):
                self.log.add_attachment("Client", attachment, b"\x0f")
                labels, pictures, icons = self.shown_in_rows()[-1]
                if expected is None:
                    self.assertEqual((pictures, icons), (1, ["download"]))
                else:
                    self.assertEqual((labels, pictures, icons), expected)
        self.assertEqual(self.lines()[:3], ["[Client]: read this", "", "[CIPHERTEXT] 0f"])

    def test_each_row_plays_and_downloads_its_own_attachment(self):
        first, second = Attachment.voice(b"first"), Attachment.voice(b"second")
        self.log.add_attachment("You", first, b"")
        self.log.add_attachment("You", second, b"")
        for name, calls in (("play", self.played), ("download", self.downloaded)):
            for button in self.icon_buttons(self.theme.icons[name]):
                button.invoke()
            self.assertCountEqual(calls, [first, second])


if __name__ == "__main__":
    unittest.main()
