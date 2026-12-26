"""Doctor's copy-paste `rm` fixes quote the path but leave `~` for the shell to expand (#105).
The old-home `rm -r` fix is tested in test_doctor_home.py."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from brainrc.doctor import _link_finding, _stray_link_findings, shell_path
from brainrc.plan import Link
from support import bare_env, home_env, symlink


def sh_path(path: Path) -> str:
    """How sh prints a path: as is, or on Windows (Git Bash) with / and C:/ written as /c/."""
    s = path.as_posix()
    return f"/{path.drive[0].lower()}{s[2:]}" if os.name == "nt" and path.drive else s


class ShellPathTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "my home"
        self.home.mkdir()
        patcher = mock.patch.dict(os.environ, home_env(self.home))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_plain_paths_are_unchanged(self):
        self.assertEqual(shell_path(self.home / ".claude/skills/review"), "~/.claude/skills/review")
        self.assertEqual(shell_path(self.home), "~")

    def test_spaces_and_quotes_are_quoted_after_the_tilde(self):
        self.assertEqual(shell_path(self.home / "My Skills/it's"), "~/'My Skills/it'\"'\"'s'")
        self.assertEqual(shell_path(Path("/opt/a b/c")), "'/opt/a b/c'")

    def test_a_sibling_of_home_is_not_shortened(self):
        sibling = self.home.parent / (self.home.name + "e") / ".claude/x"  # "my homee" beside "my home"
        self.assertEqual(shell_path(sibling), f"'{sibling.as_posix()}'")
        nested = Path("/srv", *self.home.parts[1:], "old")  # home's path inside another
        self.assertEqual(shell_path(nested), f"'{nested.as_posix()}'")

    def test_the_shell_reads_back_the_same_path(self):
        for path in (self.home / "My Skills/it's", self.home / "a;rm -rf x", Path("/opt/a b/$HOME")):
            out = subprocess.run(
                ["sh", "-c", f"printf %s {shell_path(path)}"], capture_output=True, text=True, env=bare_env(self.home)
            )
            self.assertEqual(out.stdout, sh_path(path))


class DoctorFixQuotingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        self.home.mkdir()

    def env(self):
        return mock.patch.dict(os.environ, home_env(self.home))

    def test_broken_link_fix_quotes_the_link(self):
        dest = self.home / "Skills Dir" / "review"
        dest.parent.mkdir()
        symlink(dest, self.home / "gone repo" / "review")
        with self.env():
            level, what, fix = _link_finding(Link("claude", dest, self.home / "repo/skills/review"), [])  # pyright: ignore[reportGeneralTypeIssues] - test code: a wrong type fails the test
        self.assertEqual(level, "FAIL")
        self.assertTrue(fix.startswith("rm ~/'Skills Dir/review' && "), fix)

    def test_stray_broken_link_fix_quotes_the_link(self):
        skills = self.home / "Skills Dir"
        skills.mkdir()
        symlink(skills / "old one", self.home / "gone")
        harnesses = {"claude": {"skills": "~/Skills Dir"}}
        with self.env(), mock.patch("brainrc.doctor.load_harnesses", return_value=harnesses):
            [(level, what, fix)] = _stray_link_findings(set())
        self.assertEqual(level, "WARN")
        self.assertEqual(fix, "rm ~/'Skills Dir/old one'")


if __name__ == "__main__":
    unittest.main()
