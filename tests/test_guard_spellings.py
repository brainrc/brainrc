"""Generated spellings (#511): every way tests/guard_spellings.py writes a guard sample or near miss
gets the decision the sample gets, and a sample that is only text (a commit message, a search
pattern, an echo) gets none. `python3 tests/guard_spellings.py -v` prints each difference."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import support  # noqa: E402, F401 - keeps the guard log off
from guard_spellings import Judge, differences, mentions, variants  # noqa: E402
from support import rmtree  # noqa: E402


class SpellingsTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(rmtree, tmp)
        old = os.environ.get("BRAINRC_HOME")
        self.addCleanup(lambda: os.environ.pop("BRAINRC_HOME") if old is None else os.environ.update(BRAINRC_HOME=old))
        self.judge = Judge(tmp)

    def test_every_spelling_gets_the_samples_decision_and_no_mention_asks(self):
        found = [
            f"{rule} [{kind}] {command!r}: the sample gets {expected}, this gets {got}"
            for rule, _, kind, command, expected, got in differences(self.judge)
        ]
        self.assertEqual(found, [], "\n".join(found[:40]))

    def test_the_generator_writes_every_spelling_the_brief_lists(self):
        kinds = {kind for kind, _ in variants("git push origin main")}
        self.assertEqual(
            kinds,
            {
                "sudo",
                "env X=1",
                "timeout 5",
                "nohup",
                "quoted words",
                "path to program",
                "bash -c",
                "echo | sh",
                "heredoc to sh",
                "$(...)",
                "backticks",
                "line join",
                "true &&",
                "variable",
            },
        )
        self.assertEqual({p for p, _ in mentions("git push")}, {"commit message", "search", "echo"})
        # a sample of more than one command is wrapped whole
        self.assertNotIn("sudo", {kind for kind, _ in variants("cd x; git push")})

    def test_the_judge_tells_spellings_apart(self):
        # the check itself: a spelling the guards do miss shows as a difference
        self.assertNotEqual(self.judge("git push origin main"), self.judge("git pull origin main"))
        self.assertEqual(self.judge("git push origin main"), self.judge("sudo git push origin main"))


if __name__ == "__main__":
    unittest.main()
