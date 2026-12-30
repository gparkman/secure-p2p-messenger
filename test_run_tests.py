import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from run_tests import FILES_AT_ONCE

SCRIPT = Path(__file__).with_name("run_tests.py")
PASSING = "import unittest\nclass SomeTest(unittest.TestCase):\n    def test_one(self):\n        pass\n"
OLD_CALL = PASSING.replace("pass", "__import__('warnings').warn('old', DeprecationWarning)")


class RunTestsTest(unittest.TestCase):
    def run_script(self, files, *options):
        with TemporaryDirectory() as folder:
            for name, text in files.items():
                Path(folder, name).parent.mkdir(exist_ok=True)
                Path(folder, name).write_text(text)
            command = [sys.executable, *options, str(SCRIPT)]
            environment = {**os.environ, "PYTHONWARNINGS": ""}
            ended = subprocess.run(command, cwd=folder, env=environment, capture_output=True, text=True)
        return ended.returncode, ended.stdout + ended.stderr

    def test_it_passes_when_every_file_passes(self):
        files = {"test_one.py": PASSING, "app/__init__.py": "", "app/test_two.py": PASSING}
        self.assertEqual(self.run_script(files), (0, "2 tests: OK\n"))

    def test_every_process_loads_the_tests_before_any_test_runs(self):
        counting = "import os\nos.mkdir(f'loaded-{os.getpid()}')\n" + PASSING.replace(
            "pass", f"self.assertEqual(sum(name.startswith('loaded-') for name in os.listdir()), {FILES_AT_ONCE})"
        )
        self.assertEqual(self.run_script({"test_one.py": counting}), (0, "1 tests: OK\n"))

    def test_it_shows_skipped_tests_known_bugs_and_warnings(self):
        skipping = PASSING.replace("pass", "self.skipTest('not here')")
        known_bug = PASSING.replace("def", "@unittest.expectedFailure\n    def").replace("pass", "self.fail()")
        for shown, text in (
            ("skipped=1", skipping),
            ("expected failures=1", known_bug),
            ("DeprecationWarning: old", OLD_CALL),
        ):
            with self.subTest(shown):
                exit_code, output = self.run_script({"test_one.py": text})
                self.assertEqual(exit_code, 0)
                self.assertIn(shown, output)

    def test_it_fails_and_says_why(self):
        failing = PASSING.replace("pass", "self.fail('oh no')")
        passing_later = PASSING.replace("pass", "__import__('time').sleep(0.5)")
        load_once = "import os\nos.mkdir('loaded')\n" + PASSING
        end_early = PASSING.replace("pass", "__import__('os')._exit(0)")
        quit_first = "import sys\ndef {}(*_):\n    sys.exit(0)\n" + PASSING
        end_badly = PASSING.replace("pass", "__import__('atexit').register(__import__('os')._exit, 3)")
        for problem, files, options, reason in (
            ("a test fails first", {"test_bad.py": failing, "test_later.py": passing_later}, (), "oh no"),
            ("a test fails", {"app/__init__.py": "", "app/test_bad.py": failing}, (), "oh no"),
            ("a file can't be loaded", {"test_bad.py": "import nothing_like_this"}, (), "nothing_like_this"),
            ("a file only loads once", {"test_bad.py": load_once}, (), "loaded different tests"),
            ("a test ends the process", {"test_bad.py": end_early}, (), "terminated abruptly"),
            ("a file quits before its tests", {"test_bad.py": quit_first.format("setUpModule")}, (), "called sys.exit"),
            ("a file quits while loading", {"test_bad.py": quit_first.format("load_tests")}, (), "called sys.exit"),
            ("a process crashes after its tests", {"test_bad.py": end_badly}, (), "2 tests: FAILED"),
            ("a warning counts as an error", {"test_bad.py": OLD_CALL}, ("-Werror::DeprecationWarning",), "old"),
            ("there are no tests", {}, (), "0 tests: FAILED"),
        ):
            with self.subTest(problem):
                exit_code, output = self.run_script({"test_good.py": PASSING, **files} if files else {}, *options)
                self.assertEqual(exit_code, 1)
                self.assertIn(reason, output)


if __name__ == "__main__":
    unittest.main()
