import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

PROJECT_FOLDER = Path(__file__).parent
MAX_LINES = 300
MAX_LINES_WITH_A_REASON = 400
REASONS: dict[str, str] = {}
CHECKED_SUFFIXES = {".py", ".md", ".toml", ".yml"}


def find_long_files(folder, reasons):
    long_files = {}
    for path in folder.rglob("*"):
        name = path.relative_to(folder).as_posix()
        if path.suffix not in CHECKED_SUFFIXES or name.startswith((".venv/", ".git/")):
            continue
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        if line_count > (MAX_LINES_WITH_A_REASON if reasons.get(name) else MAX_LINES):
            long_files[name] = line_count
    return long_files


class FileLengthTest(unittest.TestCase):
    def test_no_file_is_too_long(self):
        self.assertEqual(find_long_files(PROJECT_FOLDER, REASONS), {}, "split these files by what the code does")

    def test_a_reason_allows_400_lines_and_no_more(self):
        with TemporaryDirectory() as folder:
            for line_count in (300, 301, 400, 401):
                Path(folder, f"{line_count}.py").write_text("\n" * line_count)
            reasons = {"400.py": "a reason", "401.py": "a reason"}
            self.assertEqual(find_long_files(Path(folder), reasons), {"301.py": 301, "401.py": 401})


if __name__ == "__main__":
    unittest.main()
