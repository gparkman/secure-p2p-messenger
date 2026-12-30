import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from secure_p2p.connection.protocol import Attachment
from secure_p2p.window.downloads import DOWNLOADS_FOLDER, save_to_downloads


class SaveToDownloadsTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "Downloads"

    def test_keeps_a_file_that_already_has_the_name(self):
        first = save_to_downloads(Attachment("photo.png", b"first"), self.folder)
        second = save_to_downloads(Attachment("photo.png", b"second"), self.folder)
        self.assertEqual((first.name, second.name), ("photo.png", "photo (1).png"))
        self.assertEqual((first.read_bytes(), second.read_bytes()), (b"first", b"second"))

    def test_a_name_from_the_other_side_stays_in_the_folder(self):
        for name in (
            "../../evil.txt",
            "..\\..\\evil.txt",
            "/etc/evil",
            "C:\\evil.txt",
            "a.txt:hidden",
            "..",
            "",
            "\x00",
        ):
            with self.subTest(name=name):
                path = save_to_downloads(Attachment(name, b"content"), self.folder)
                self.assertEqual(path.resolve().parent, self.folder.resolve())
                self.assertIn(path.name, [saved.name for saved in self.folder.iterdir()])
                self.assertEqual(path.read_bytes(), b"content")

    def test_names_windows_cannot_store_are_still_saved(self):
        for name in ("NUL", "con.txt", "x" * 5000 + ".png", "🎧" * 300 + "." + "y" * 300):
            with self.subTest(name=name[:20]):
                self.assertEqual(save_to_downloads(Attachment(name, b"content"), self.folder).read_bytes(), b"content")
        self.assertIn("_NUL", [saved.name for saved in self.folder.iterdir()])

    def test_files_go_to_the_persons_downloads_folder(self):
        self.assertEqual(DOWNLOADS_FOLDER, Path.home() / "Downloads")

    def test_a_file_without_a_name_gets_one(self):
        self.assertEqual(save_to_downloads(Attachment("..", b""), self.folder).name, "download")

    def test_a_long_name_is_never_cut_inside_a_letter(self):
        path = save_to_downloads(Attachment("a" + "é" * 200 + ".txt", b""), self.folder)
        self.assertEqual(path.name, "a" + "é" * 89 + ".txt")

    def test_text_direction_marks_cannot_disguise_an_extension(self):
        self.assertEqual(save_to_downloads(Attachment("photo\u202egnp.exe", b""), self.folder).name, "photo_gnp.exe")

    def test_a_voice_clip_is_saved_as_wav(self):
        self.assertEqual(save_to_downloads(Attachment.voice(b"clip"), self.folder).suffix, ".wav")


if __name__ == "__main__":
    unittest.main()
