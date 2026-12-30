import unittest
from tkinter import ttk

from secure_p2p.window.chat_window_test_support import ChatWindowTest
from secure_p2p.window.theme import px
from secure_p2p.window.window_test_support import find_all, is_shown, text_of


class WindowLayoutTest(ChatWindowTest):
    def test_everything_fits_in_the_smallest_window(self):
        self.root.update_idletasks()
        needed = self.root.winfo_reqwidth()
        self.assertEqual(self.root.minsize(), (max(px(800), needed), px(300)))
        top_row = [each for kind in (ttk.Label, ttk.Entry, ttk.Radiobutton) for each in find_all(self.root, kind)]
        self.assertEqual(len(top_row), 10)
        self.assertEqual([part for part in (*top_row, self.log, self.typing_area) if not is_shown(part)], [])

    def test_the_top_row_keeps_its_order_words_and_gaps(self):
        self.root.update_idletasks()
        row = sorted(self.window._connection_bar.frame.winfo_children(), key=lambda part: part.winfo_x())
        words = [part.cget("width") if type(part) is ttk.Entry else text_of(part) for part in row]
        entries = ["IP:", 14, "Port:", 5, "Password:", 12]
        self.assertEqual(words, [*entries, "Host", "Connect", "Disconnect", "Key Length:", "256", "128", "56"])
        gaps = [
            after.winfo_x() - before.winfo_x() - before.winfo_width()
            for before, after in zip(row, row[1:], strict=False)
        ]
        self.assertEqual(gaps, [px(5), px(7), px(5), px(7), px(5), 2 * px(7), *[px(7)] * 6])

    def test_the_chat_fills_the_space_between_the_top_row_and_the_message_box(self):
        self.root.update_idletasks()
        self.assertEqual(self.root.geometry().split("+")[0], f"{self.root.minsize()[0]}x{px(600)}")
        parts = (self.window._connection_bar.frame, self.window._chat_log.frame, self.window._message_box.frame)
        edges = [
            0,
            *(edge for part in parts for edge in (part.winfo_y(), part.winfo_y() + part.winfo_height())),
            px(600),
        ]
        self.assertEqual([edges[at + 1] - edges[at] for at in (0, 2, 4, 6)], [px(12), px(7), px(7), px(12)])
        self.assertEqual([part.winfo_x() for part in parts], [px(12)] * 3)
        self.assertEqual([part.winfo_width() for part in parts], [self.root.minsize()[0] - 2 * px(12)] * 3)


if __name__ == "__main__":
    unittest.main()
