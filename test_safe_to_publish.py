"""Keeps the repository safe to make public. A failure names the file or commit, not the text it found."""

import re
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

PROJECT_FOLDER = Path(__file__).parent
PRIVATE_TEXT = {
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY",
    "login token": r"\b(AKIA[0-9A-Z]{16}|gh[a-z]_\w{36}|github_pat_\w{22}|sk-[\w-]{20}|xox[a-z]-\w{10}|AIza[\w-]{35})",
    "home folder": r"(?i)/Users/\w|/home/\w|[A-Z]:\\+Users\\+\w",
    "email address": r"(?i)\w(?<!noreply)@(?!users\.noreply\.github\.com)[\w-]+\.[a-z]",
}
# Making a repository public shows every branch, not only this one.
EVERY_COMMIT = ("HEAD", "--branches", "--remotes", "--tags")


def git(folder, *arguments, names=""):
    command = ["git", "-C", str(folder), "-c", "core.quotePath=false", *arguments]
    # Bytes, because Windows would end each name with a carriage return.
    result = subprocess.run(command, capture_output=True, input=names.encode())
    # `check-ignore` answers 1 when it finds nothing. Real failures are higher.
    if result.returncode > 1:
        raise RuntimeError(result.stderr.decode(errors="replace"))
    return result.stdout.decode(errors="replace")


def private_kinds(text):
    # PowerShell writes UTF-16, which puts an empty byte after each letter.
    return [kind for kind, pattern in PRIVATE_TEXT.items() if re.search(pattern, text.replace("\0", ""))]


def find_private_files(folder):
    """Checks what is committed, staged, or could be."""
    names = git(folder, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    paths = {name: folder / name for name in names}
    texts = {name: path.read_text("utf-8", "replace") for name, path in paths.items() if path.is_file()}
    texts["staged changes"] = git(folder, "diff", "--cached", "--text", "--no-textconv")
    return {name: kinds for name, text in texts.items() if (kinds := private_kinds(f"{name}\n{text}"))}


def find_private_commits(folder):
    """Checks every commit's changes, message and emails. Deleting a file later doesn't take it out of the history."""
    form = "--format=%x00commit %H %ae %ce %B"
    log = git(folder, "log", *EVERY_COMMIT, "-p", "-m", "--text", "--no-textconv", form)
    commits = re.split(r"\0commit (?=[0-9a-f]{40} )", log)[1:]
    return {commit[:7]: kinds for commit in commits if (kinds := private_kinds(commit))}


def find_ignored_names(folder):
    """Finds names that .gitignore keeps out but someone committed anyway."""
    names = git(folder, "log", *EVERY_COMMIT, "-m", "--name-only", "--format=") + git(folder, "ls-files")
    matches = git(folder, "check-ignore", "--no-index", "--verbose", "--stdin", names=names).splitlines()
    # Each computer can also have its own ignore rules, which say nothing about this repository.
    return sorted({match.split("\t")[1] for match in matches if match.startswith(".gitignore:")})


@unittest.skipUnless((PROJECT_FOLDER / ".git").exists(), "this copy has no history to check")
class SafeToPublishTest(unittest.TestCase):
    def test_no_file_holds_anything_private(self):
        self.assertEqual(find_private_files(PROJECT_FOLDER), {})

    def test_no_commit_holds_anything_private(self):
        is_shallow = git(PROJECT_FOLDER, "rev-parse", "--is-shallow-repository").strip()
        self.assertEqual(is_shallow, "false", "this copy is missing old commits, so fetch them first")
        self.assertEqual(find_private_commits(PROJECT_FOLDER), {}, "use your GitHub no-reply address to commit")
        self.assertEqual(find_ignored_names(PROJECT_FOLDER), [])


class FindingTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        git(self.folder, "init")
        (self.folder / ".gitignore").write_text((PROJECT_FOLDER / ".gitignore").read_text())
        self.commit()

    def commit(self, message="a change", email="1+someone@users.noreply.github.com"):
        git(self.folder, "add", "--all", "--force")
        who = ("-c", "user.name=someone", "-c", f"user.email={email}", "-c", "commit.gpgsign=false")
        git(self.folder, *who, "commit", "--allow-empty", "--message", message)
        return git(self.folder, "log", "-1", "--format=%H")[:7]

    def test_private_text_is_found_before_and_after_it_is_committed_and_deleted(self):
        # Split, so this file doesn't fail its own check.
        for kind, sample, encoding in (
            ("private key", "-----BEGIN " + "OPENSSH PRIVATE KEY-----", "utf-8"),
            ("login token", "ghp_" + "a1" * 18, "utf-8"),
            ("login token", "AKIA" + "ABCD" * 4, "utf-8"),
            ("login token", "sk-ant-" + "a1" * 20, "utf-16"),
            ("home folder", "/Users/" + "someone/notes", "utf-8"),
            ("home folder", "c:\\users\\" + "someone", "utf-16"),
            ("email address", "Someone" + "@EXAMPLE.COM", "utf-8"),
        ):
            with self.subTest(kind=kind, sample=sample[:6]):
                # Windows doesn't allow quotes in a name.
                notes = self.folder / ("my notes ✓.txt" if sys.platform == "win32" else 'my "notes" ✓.txt')
                notes.write_text(f"first line\n{sample}\n", encoding)
                self.assertEqual(find_private_files(self.folder), {notes.name: [kind]})
                git(self.folder, "add", "--all")
                notes.unlink()
                self.assertEqual(find_private_files(self.folder), {"staged changes": [kind]})
                notes.write_text(f"first line\n{sample}\n", encoding)
                added = self.commit()
                notes.unlink()
                deleted = self.commit()
                self.assertEqual(find_private_files(self.folder), {})
                found = find_private_commits(self.folder)
                self.assertEqual((found[added], found[deleted]), ([kind], [kind]))

    def test_a_commit_shows_no_email_address_on_any_branch(self):
        self.commit("a change\n\nCo-authored-by: Someone <noreply@example.com>")
        self.assertEqual(find_private_commits(self.folder), {})
        git(self.folder, "checkout", "-b", "side")
        by_author = self.commit(email="someone" + "@example.com")
        in_message = self.commit("thanks to someone" + "@example.com")
        git(self.folder, "checkout", "-")
        self.assertEqual(set(find_private_commits(self.folder)), {by_author, in_message})

    def test_private_files_are_ignored_and_found_if_committed_anyway(self):
        names = [".env", ".env.local", "_netrc", "credentials.json", "id_ed25519", "server.key", "server.pem"]
        for name in names:
            (self.folder / name).write_text("private")
        self.assertEqual(git(self.folder, "status", "--porcelain"), "")
        self.assertEqual(find_ignored_names(self.folder), [])
        (self.folder / ".git" / "info" / "exclude").write_text("README.md\n")
        (self.folder / "README.md").write_text("ignored on this computer only")
        self.commit()
        self.assertEqual(find_ignored_names(self.folder), names)


if __name__ == "__main__":
    unittest.main()
