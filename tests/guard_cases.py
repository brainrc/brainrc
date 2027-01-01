"""The shared guard rule tests (E11, #116): every harness's guard must decide the acme example's
[[guard.deny]] for `acme-deploy prod` as Claude Code's does. A test class mixes in
SharedGuardRuleCases and defines verdict(command, cwd): "deny" for a refusal, "ask" for a prompt or
for a call blocked only because the harness can't ask, None for no objection. A harness whose guard
sees MCP calls also defines mcp_verdict(tool, tool_input, cwd), with the tool named as Claude Code
names it (mcp__<server>__<tool>)."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from guard_corpus import combine
from guard_corpus import load as corpus
from guard_samples import BUILTIN, MCP, SECRETS
from support import rmtree

REPO = Path(__file__).resolve().parent.parent
ACME = REPO / "examples" / "pack-acme"

# Run where the acme pack applies, each must be refused however the program is wrapped.
DENIED = [
    "acme-deploy prod",
    "acme-deploy --verbose prod --wait",
    "/opt/acme/bin/acme-deploy prod",
    "cd svc && acme-deploy prod",
    "bash -c 'acme-deploy prod'",
    'sh -lc "echo hi; acme-deploy prod"',
    "echo $(acme-deploy prod)",
    "sudo -E env REGION=eu acme-deploy prod",
    "bash -c \"bash -c 'acme-deploy prod'\"",
    "sudo -u deploy acme-deploy prod",
    "sudo -Eu deploy acme-deploy prod",
    "sudo --user deploy acme-deploy prod",
    "timeout 60 acme-deploy prod",
    "timeout -s KILL 60 acme-deploy prod",
    "nice -n 5 acme-deploy prod",
    "env -C /tmp acme-deploy prod",
    "env -S 'acme-deploy prod'",
    "exec -a x acme-deploy prod",
    "command acme-deploy prod",
]
# (command, where): the near misses that must pass. where is "acme", "personal" or "outside".
PASSED = [
    ("acme-deploy prod", "personal"),  # outside acme repos
    ("bash -c 'acme-deploy prod'", "personal"),
    ("acme-deploy prod", "outside"),  # not in a repo at all
    ("acme-deploy staging", "acme"),  # not prod
    ("echo acme-deploy prod", "acme"),  # prod isn't what runs
    ("acme-deploy-docs prod", "acme"),  # another program
    ("sudo -u acme-deploy prod", "acme"),  # the user's name, not the program
    ("timeout acme-deploy prod", "acme"),  # prod is the program here
]


def _repo(root: Path, name: str, remote: str) -> Path:
    repo = root / name
    (repo / ".git").mkdir(parents=True)
    (repo / ".git/config").write_text(f'[remote "origin"]\n\turl = {remote}\n')
    (repo / ".git/HEAD").write_text("ref: refs/heads/main\n")
    (repo / "src").mkdir()
    return repo


if TYPE_CHECKING:  # the type checker reads the mixin as the TestCase it is mixed into
    _Base = unittest.TestCase
else:
    _Base = object


class SharedGuardRuleCases(_Base):
    """Mix into a unittest.TestCase; sets $BRAINRC_HOME to a home holding the acme pack's rules."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        sys.path.insert(0, str(REPO))
        from brainrc import guard
        from brainrc.sources import load_pack

        cls.tmp = Path(tempfile.mkdtemp()).resolve()
        cls.home = cls.tmp / "brainrc-home"
        cls.home.mkdir()
        cls.old_home = os.environ.get("BRAINRC_HOME")
        os.environ["BRAINRC_HOME"] = str(cls.home)  # before the render, which reads guard.local.toml
        (cls.home / "guard-rules.json").write_text(guard.render([load_pack(ACME, "acme")]))  # pyright: ignore[reportArgumentType] - test code: a wrong type fails the test
        cls.places = {
            "acme": _repo(cls.tmp, "app", "git@github.com:acme/app.git"),
            "personal": _repo(cls.tmp, "dotfiles", "git@github.com:me/dotfiles.git"),
            "outside": cls.tmp,
        }
        cls.acme_repo, cls.personal_repo = cls.places["acme"], cls.places["personal"]

    @classmethod
    def tearDownClass(cls):
        if cls.old_home is None:
            os.environ.pop("BRAINRC_HOME", None)
        else:
            os.environ["BRAINRC_HOME"] = cls.old_home
        rmtree(cls.tmp)
        super().tearDownClass()

    def verdict(self, command: str, cwd: Path) -> str | None:
        raise NotImplementedError

    def secrets_verdict(self, command: str, cwd: Path) -> str | None:
        return self.verdict(command, cwd)  # a harness runs both guards on a shell call

    mcp_verdict = None  # a harness whose guard sees no MCP calls leaves it unset

    def test_shared_denies_inside_an_acme_repo_however_it_is_wrapped(self):
        for command in DENIED:
            with self.subTest(command=command):
                self.assertEqual(self.verdict(command, self.acme_repo / "src"), "deny")

    def test_shared_near_misses_pass(self):
        for command, where in PASSED:
            with self.subTest(command=command, where=where):
                self.assertIsNone(self.verdict(command, self.places[where]))

    def test_shared_every_built_in_rule_decides_its_samples(self):
        # #425: each rule's risky samples ask and its near misses pass, in every harness
        for rule_id, (risky, near) in BUILTIN.items():
            for command in risky:
                with self.subTest(rule=rule_id, command=command):
                    self.assertEqual(self.verdict(command, self.personal_repo), "ask")
            for command in near:
                with self.subTest(rule=rule_id, near_miss=command):
                    self.assertIsNone(self.verdict(command, self.personal_repo))

    def test_shared_guard_secrets_bash_checks_decide_their_samples(self):
        # #465: guard_secrets' gate-file, guard-config, git-runs-write and secret-file checks
        for rule, (decision, risky, near) in SECRETS.items():
            for command in risky:
                with self.subTest(rule=rule, command=command):
                    self.assertEqual(self.secrets_verdict(command.format(home=self.home), self.personal_repo), decision)
            for command in near:
                with self.subTest(rule=rule, near_miss=command):
                    self.assertIsNone(self.secrets_verdict(command.format(home=self.home), self.personal_repo))

    def test_shared_the_replay_corpus_keeps_its_decisions(self):
        # #512: every ordinary command in tests/guard_corpus.json, decided as the file records
        moved = []
        for command, expected in corpus():
            got = self.verdict(command, self.personal_repo)
            if type(self).secrets_verdict is not SharedGuardRuleCases.secrets_verdict:
                got = combine(got, self.secrets_verdict(command, self.personal_repo))  # Claude Code: two hooks
            # A harness that reports an allow must match the corpus's allow; one whose hook turns an allow
            # into no objection (it has no allow to give) reads the corpus's allow as none.
            if (got if got == "allow" else combine(got)) != (
                expected if got == "allow" or expected != "allow" else None
            ):
                moved.append(f"{command!r}: the corpus says {expected}, this harness says {got}")
        self.assertEqual(moved, [], "\n".join(moved))

    def test_shared_the_mcp_decisions_decide_their_samples(self):
        # #465: write words, pinned annotations, hard words, people and SQL in the arguments
        if self.mcp_verdict is None:
            self.skipTest("this harness's guard sees no MCP calls")  # Cursor, Antigravity, Copilot
        pins = self.home / "mcp-pins.json"
        for check, (risky, near) in MCP.items():
            for expected, calls in (("ask", risky), (None, near)):
                for tool, args, hints in calls:
                    _, server, name = tool.split("__")
                    if hints:
                        pins.write_text(json.dumps({"servers": {server: {"annotations": {name: hints}}}}))
                    try:
                        with self.subTest(check=check, tool=tool, expected=expected):
                            self.assertEqual(self.mcp_verdict(tool, args, self.personal_repo), expected)
                    finally:
                        pins.unlink(missing_ok=True)

    def test_shared_the_acme_rules_decide_their_samples(self):
        # #425: a pack rule's samples, from pack.toml, decided as validate reads them
        from brainrc.sources import load_pack

        for action in ("deny", "ask"):
            for rule in load_pack(ACME, "acme").meta["guard"].get(action, []):
                if "match" not in rule:
                    continue  # verdict() runs commands; tool rules have their own tests
                for command in rule["samples"]:
                    with self.subTest(command=command):
                        self.assertEqual(self.verdict(command, self.acme_repo), action)
                for command in rule["near_misses"]:
                    with self.subTest(near_miss=command):
                        self.assertIsNone(self.verdict(command, self.acme_repo))

    def test_shared_a_pack_deny_wins_over_core_asking(self):
        self.assertEqual(self.verdict("git push && acme-deploy prod", self.acme_repo), "deny")
        self.assertEqual(self.verdict("git push && acme-deploy prod", self.personal_repo), "ask")

    def test_shared_a_missing_or_broken_rules_file_changes_nothing(self):
        broken = self.tmp / "broken"
        broken.mkdir(exist_ok=True)
        (broken / "guard-rules.json").write_text("{not json")
        try:
            for home in (self.tmp / "nowhere", broken):
                os.environ["BRAINRC_HOME"] = str(home)
                with self.subTest(home=home.name):
                    self.assertIsNone(self.verdict("acme-deploy prod", self.acme_repo))
                    self.assertEqual(self.verdict("git push", self.acme_repo), "ask")
        finally:
            os.environ["BRAINRC_HOME"] = str(self.home)


def from_message(message: str) -> str:
    """A blocked call's message -> "deny" for a refusal, "ask" for a block in place of a prompt."""
    return "ask" if "ask the user to run it themselves" in message else "deny"
