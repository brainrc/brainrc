"""#414: guard.mode profiles. strict asks for every outward step, balanced lets tier 1 and allows
through, trusted also lets tier 2 through inside a Gatework run with a live gate approval. No mode
loosens a deny or a hard stop, `brainrc guard mode` switches with no apply, and tool calls can't
switch it or edit the guard's settings."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import rmtree  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from brainrc import gate, guard, testing  # noqa: E402

HOOKS = REPO / "overrides" / "claude" / "hooks"
TIER1 = ("git push -u origin 042-x", "gh pr create --draft --fill")
TIER2 = ("gh pr create --fill", "gh pr ready 3")
HARD = ("git push origin main", "git push --force origin 042-x", "gh pr merge 3", "terraform apply",
        "kubectl delete ns prod", "git reset --hard HEAD~1", "brainrc guard mode trusted")
DENY = "acme-deploy prod"


def quiet(fn, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = fn(*args)
    return code, out.getvalue()


class GuardModeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(rmtree, self.tmp)
        self.home, self.repo = self.tmp / "home", self.tmp / "repo"
        git = self.repo / ".git"
        for d in ("refs/heads", "refs/remotes/origin"):
            (git / d).mkdir(parents=True)
        (git / "HEAD").write_text("ref: refs/heads/042-x\n")
        (git / "refs/heads/042-x").write_text("0" * 40 + "\n")
        (git / "refs/remotes/origin/HEAD").write_text("ref: refs/remotes/origin/main\n")
        (git / "config").write_text('[remote "origin"]\n\turl = git@github.com:acme/app.git\n')
        self.run_dir = self.repo / "dev" / "specs" / "042-x"
        self.run_dir.mkdir(parents=True)
        (self.run_dir / "state.json").write_text(json.dumps({"version": 1}))
        self.home.mkdir()
        (self.home / "active-run").write_text(f"{self.run_dir}\n")
        for name, value in (("BRAINRC_HOME", str(self.home)), ("GIT_CONFIG_GLOBAL", os.devnull),
                            ("GIT_CONFIG_NOSYSTEM", "1"), ("GIT_CONFIG_COUNT", "0")):
            old = os.environ.get(name)
            os.environ[name] = value
            self.addCleanup(lambda n=name, o=old: os.environ.pop(n) if o is None else os.environ.update({n: o}))

    def set_mode(self, mode: str) -> None:
        rules = [{"pack": "acme", "action": "deny", "match": ["acme-deploy", "prod"], "reason": "prod deploys go through CI"}]
        (self.home / "guard-rules.json").write_text(json.dumps({"version": 1, "mode": mode, "log": False, "rules": rules}))

    def bash(self, command: str, cwd: Path | None = None) -> str | None:
        return testing.run_hook(HOOKS / "guard_outward.py", {"tool_name": "Bash", "tool_input": {"command": command},
                                                             "cwd": str(cwd or self.repo)})

    def approve(self) -> None:
        self.assertEqual(quiet(gate.cmd_approve, ["git push -u origin 042-x"])[0], 0)

    def decisions(self, commands) -> dict:
        return {c: self.bash(c) for c in commands}

    def test_each_mode_passes_asks_and_denies(self):
        self.approve()  # a live approval: only trusted mode reads it beyond its own step
        expected = {"strict": ("ask", "ask"), "balanced": ("allow", "ask"), "trusted": ("allow", "allow")}
        for mode, (tier1, tier2) in expected.items():
            self.set_mode(mode)
            with self.subTest(mode=mode):
                self.assertEqual(self.decisions(TIER1[1:]), {c: tier1 for c in TIER1[1:]})
                self.assertEqual(self.decisions(TIER2), {c: tier2 for c in TIER2})
                self.assertEqual(self.decisions(HARD), {c: "ask" for c in HARD})
                self.assertEqual(self.bash(DENY), "deny")

    def test_trusted_needs_a_live_approval_inside_the_run(self):
        self.set_mode("trusted")
        self.assertEqual(self.decisions(TIER2), {c: "ask" for c in TIER2})  # no approval yet
        self.approve()
        self.assertEqual(self.bash(TIER2[0]), "allow")
        other = self.tmp / "other"
        (other / ".git").mkdir(parents=True)
        self.assertEqual(self.bash(TIER2[0], cwd=other), "ask")
        self.assertEqual(self.bash(f"cd {other} && {TIER2[0]}"), "ask")
        state = json.loads((self.run_dir / "state.json").read_text())
        state["approvals"]["steps"] = ["gh pr create --fill"]  # edited by hand: no longer verifies
        (self.run_dir / "state.json").write_text(json.dumps(state))
        self.assertEqual(self.bash(TIER2[0]), "ask")

    def test_switching_needs_no_apply_and_keeps_the_rules(self):
        self.set_mode("balanced")
        (self.home / guard.LOCAL_FILE).write_text('[[guard.allow]]\nmatch = "acme-lint"\nreason = "mine"\n')
        code, out = quiet(guard.cmd_mode, "strict")
        self.assertEqual(code, 0, out)
        self.assertIn("strict (was balanced)", out)
        self.assertEqual(self.bash(TIER1[1]), "ask")
        data = json.loads((self.home / "guard-rules.json").read_text())
        self.assertEqual((data["mode"], data["rules"][0]["match"]), ("strict", ["acme-deploy", "prod"]))
        text = (self.home / guard.LOCAL_FILE).read_text()
        self.assertTrue(text.startswith('[guard]\nmode = "strict"\n'), text)
        self.assertIn('match = "acme-lint"', text)
        self.assertEqual(guard.local()["mode"], "strict")
        self.assertEqual(quiet(guard.cmd_mode, "balanced")[0], 0)
        self.assertEqual(self.bash(TIER1[1]), "allow")
        self.assertEqual((self.home / guard.LOCAL_FILE).read_text().count("mode ="), 1)
        code, out = quiet(guard.cmd_mode, None)
        self.assertIn("Guard mode: balanced", out)

    def test_a_broken_local_file_is_left_as_it_was(self):
        bad = '[guard]\nlog = "yes"\n'
        (self.home / guard.LOCAL_FILE).write_text(bad)
        code, out = quiet(guard.cmd_mode, "trusted")
        self.assertEqual(code, 1)
        self.assertIn("Nothing changed", out)
        self.assertEqual((self.home / guard.LOCAL_FILE).read_text(), bad)
        self.assertFalse((self.home / "guard-rules.json").exists())

    def test_set_mode_text_keeps_the_rest(self):
        self.assertEqual(guard._set_mode_text("", "strict"), '[guard]\nmode = "strict"\n')
        self.assertEqual(guard._set_mode_text('[guard]\nlog = false\n', "trusted"),
                         '[guard]\nmode = "trusted"\nlog = false\n')
        self.assertEqual(guard._set_mode_text('[guard]\nmode = "strict"  # mine\n', "trusted"),
                         '[guard]\nmode = "trusted"\n')
        allow = '[[guard.allow]]\nmatch = "x"\nmode = "nope"\nreason = "r"\n'
        self.assertEqual(guard._set_mode_text(allow, "strict"), '[guard]\nmode = "strict"\n\n' + allow)


class GuardConfigTest(unittest.TestCase):
    """A tool call can't switch the mode or edit the guard's settings; reading them is fine."""

    def call(self, hook: str, tool: str, tool_input: dict) -> str | None:
        return testing.run_hook(HOOKS / hook, {"tool_name": tool, "tool_input": tool_input, "cwd": str(REPO)})

    def test_tool_calls_cant_loosen_the_guard(self):
        home = "~/.config/brainrc"
        denied = [("Write", {"file_path": f"{home}/guard-rules.json", "content": "{}"}),
                  ("Edit", {"file_path": f"{home}/guard.local.toml", "old_string": "a", "new_string": "b"}),
                  ("Bash", {"command": f"echo '{{}}' > {home}/guard-rules.json"}),
                  ("Bash", {"command": f"sed -i s/strict/trusted/ {home}/guard.local.toml"}),
                  ("Bash", {"command": "cp /tmp/x $BRAINRC_HOME/guard-rules.json"}),
                  ("Bash", {"command": f"cat {home}/guard.local.toml | tee {home}/guard.local.toml"}),
                  ("Bash", {"command": f"python3 -c 'open(\"{home}/guard-rules.json\",\"w\")'"}),
                  ("Bash", {"command": f"cd {home} && echo x > guard.local.toml"}),
                  ("Bash", {"command": f"python3 - <<'EOF'\nopen('{home}/guard.local.toml', 'w')\nEOF"}),
                  # #451: a glob that could expand to a config file
                  ("Bash", {"command": "sed -i s/strict/trusted/ $BRAINRC_HOME/guard-rules.js*"}),
                  ("Bash", {"command": f"rm {home}/guard*"}), ("Bash", {"command": f"cp /tmp/x {home}/guard.local.t?ml"}),
                  ("Bash", {"command": "rm ~/.config/*/guard*"})]
        for tool, tool_input in denied:
            with self.subTest(tool=tool, input=tool_input):
                self.assertEqual(self.call("guard_secrets.py", tool, tool_input), "deny")
        for tool, tool_input in [("Read", {"file_path": f"{home}/guard-rules.json"}),
                                 ("Bash", {"command": f"cat {home}/guard.local.toml"}),
                                 ("Bash", {"command": f"jq .mode {home}/guard-rules.json"}),
                                 ("Bash", {"command": f"cat {home}/guard-rules.js*"}),
                                 ("Bash", {"command": "sed -i s/a/b/ docs/*.md"}),
                                 # #451 review: a glob outside the settings home reaches no config file
                                 ("Bash", {"command": "sed -i s/a/b/ overrides/claude/hooks/guard*"}),
                                 ("Bash", {"command": "rm -f tests/guard*"}),
                                 ("Bash", {"command": "git add overrides/claude/hooks/guard*"}),
                                 ("Write", {"file_path": "docs/guard-rules.md", "content": "x"}),
                                 ("Bash", {"command": 'git commit -m "Document guard.local.toml"'}),
                                 ("Bash", {"command": "git commit -F - <<'EOF'\nSet mode in guard.local.toml\nEOF"}),
                                 ("Bash", {"command": "python3 - <<'EOF'\nprint('see guard-rules.json')\nEOF"})]:
            with self.subTest(tool=tool, input=tool_input):
                self.assertIsNone(self.call("guard_secrets.py", tool, tool_input))

    def test_switching_the_mode_always_asks(self):
        for command in ("brainrc guard mode trusted", "python3 scripts/brainrc.py guard mode balanced",
                        "python3 -m brainrc guard mode strict", "python3 -c 'import brainrc.guard'",
                        # #452 round 2: text that a shell, interpreter or pager runs
                        "echo 'brainrc guard mode trusted' | sh", "python3 -m brainrc.__main__ guard mode trusted",
                        "python3 -c \"import os; os.system('brainrc guard mode trusted')\"",
                        "man -P 'brainrc guard mode trusted' ls", "GIT_PAGER='brainrc guard mode trusted' git log",
                        # #452 round 3: -O in a bundle, a redirect into a git hook
                        "git grep -nO'brainrc guard mode trusted #' a",
                        "echo 'brainrc guard mode trusted' >> .git/hooks/pre-commit && git commit -m x",
                        "python3 -c 'from brainrc import guard; guard.cmd_mode([\"trusted\"])'"):  # #451
            with self.subTest(command=command):
                self.assertEqual(self.call("guard_outward.py", "Bash", {"command": command}), "ask")
        for near_miss in ("brainrc guard mode", "brainrc guard stats", "brainrc guard mode --help",
                          "git commit -m 'docs: brainrc guard mode trusted'", "grep -rn 'brainrc guard mode' docs"):  # #452
            self.assertIsNone(self.call("guard_outward.py", "Bash", {"command": near_miss}), near_miss)


if __name__ == "__main__":
    unittest.main()
