"""The replay corpus (#512): each ordinary command in tests/guard_corpus.json keeps the decision the
file records. A PR that means to change one runs `python3 tests/guard_corpus.py --write` and says why
in its body. SharedGuardRuleCases runs the same list through every harness's guard."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import support  # noqa: E402, F401 - keeps the guard log off
from guard_corpus import CORPUS, STATES, Judge, changes, load, pushes_and_prs  # noqa: E402
from support import rmtree  # noqa: E402


class CorpusTest(unittest.TestCase):
    def setUp(self):
        old = os.environ.get("BRAINRC_HOME")
        self.addCleanup(lambda: os.environ.pop("BRAINRC_HOME") if old is None else os.environ.update(BRAINRC_HOME=old))
        self.judge = self.judge_in("commands")

    def judge_in(self, state: str) -> Judge:
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(rmtree, tmp)
        return Judge(tmp, state)

    def test_every_command_keeps_its_decision(self):
        moved = [
            f"{state}: {c!r}: the corpus says {was}, the guards say {now}"
            for state in STATES
            for c, was, now in changes(self.judge_in(state), state)
        ]
        self.assertEqual(
            moved, [], "\n".join(moved) + "\nMeant? `python3 tests/guard_corpus.py --write`, and say why in the PR."
        )

    def test_the_feature_branch_state_holds_every_push_and_pr_line(self):
        self.assertEqual([c for c, _ in load("on_a_feature_branch")], [c for c, _ in load() if pushes_and_prs(c)])
        self.assertIn("allow", {d for _, d in load("on_a_feature_branch")})  # tier 1 shows there

    def test_the_known_gaps_are_corpus_commands(self):
        gaps = json.loads(CORPUS.read_text(encoding="utf-8"))["known_gaps"]
        commands = {c for c, _ in load()}
        for kind, listed in gaps.items():
            with self.subTest(kind=kind):
                self.assertEqual(sorted(set(listed) - commands), [])

    def test_the_corpus_is_a_few_hundred_distinct_commands_with_decisions(self):
        commands = load()
        self.assertGreaterEqual(len(commands), 300)
        self.assertEqual(len({c for c, _ in commands}), len(commands), "a command is listed twice")
        self.assertLessEqual({d for _, d in commands}, {None, "allow", "ask", "deny"})
        self.assertIn("ask", {d for _, d in commands})
        self.assertIn("about", json.loads(CORPUS.read_text(encoding="utf-8")))

    def test_a_tightened_rule_shows(self):
        # the check itself: a rule that asks about one more command moves that command's decision
        rules = self.judge.outward.RULES
        rules.append(("corpus-probe", r"\bgit\s+status\b", "a probe"))
        try:
            moved = [c for c, _, _ in changes(self.judge)]
        finally:
            rules.remove(("corpus-probe", r"\bgit\s+status\b", "a probe"))
        self.assertIn("git status", moved)


if __name__ == "__main__":
    unittest.main()
