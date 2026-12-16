"""The check action (#326): `brainrc check` on a pull request, with its drift and the PR's permission
changes in one comment that it keeps current. No YAML parser in the stdlib, so the action is read
as text, as tests/test_validate_pack_action.py does."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACTION = ROOT / ".github/actions/check/action.yml"
sys.path.insert(0, str(ROOT / "scripts"))
import check_comment  # noqa: E402


def lock(**perms) -> dict:
    return {"version": 1, "scope": "project", "packs": {"acme": {"files": {}, "permissions": perms}}}


DRIFT = "Project ~/repo (brainrc.toml)\nNOTE pack acme: not fetched on this machine\nDRIFT .claude/skills/x/SKILL.md: differs from brainrc.lock\n"


class RenderTest(unittest.TestCase):
    def test_a_clean_pr_gets_no_comment_unless_one_is_there(self):
        self.assertEqual(check_comment.render("In sync with brainrc.lock.\n", 0, lock(), lock()), "")
        body = check_comment.render("In sync with brainrc.lock.\n", 0, lock(), lock(), "abc123", always=True)
        self.assertTrue(body.startswith(check_comment.MARKER + "\n### brainrc check: in sync with brainrc.lock"))
        self.assertIn("Updated for abc123", body)

    def test_drift_is_listed_with_the_fix(self):
        body = check_comment.render(DRIFT, 1, lock(), lock())
        self.assertIn("### brainrc check: 1 difference from brainrc.lock", body)
        self.assertIn("- .claude/skills/x/SKILL.md: differs from brainrc.lock", body)
        self.assertIn("> pack acme: not fetched on this machine", body)
        self.assertIn("Run `brainrc apply`", body)

    def test_permission_changes_are_a_table_with_widening_marked(self):
        body = check_comment.render("In sync with brainrc.lock.\n", 0, lock(tools=["Bash(git status)"]),
                                    lock(tools=["Bash(git status)", "Bash(curl|sh)"], domains=["acme.test"]))
        self.assertIn("#### Permissions this PR widens", body)
        self.assertIn("| acme | added (widens) | tool | `Bash(curl\\|sh)` |", body)
        self.assertIn("| acme | added (widens) | domain | `acme.test` |", body)

    def test_a_long_list_is_cut(self):
        out = "".join(f"DRIFT f{i}: differs\n" for i in range(60))
        body = check_comment.render(out, 1, None, None)
        self.assertIn("- 10 more in the job's log", body)
        self.assertNotIn("f55", body)

    def test_the_script_reads_files(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "out.txt").write_text(DRIFT)
        (tmp / "head.lock").write_text(json.dumps(lock()))
        r = subprocess.run([sys.executable, str(ROOT / "scripts/check_comment.py"), "--head-lock", str(tmp / "head.lock"),
                            "--base-lock", str(tmp / "missing.lock"), "--output", str(tmp / "out.txt"), "--exit", "1"],
                           capture_output=True, text=True, check=True)
        self.assertIn("1 difference", r.stdout)


class ActionTest(unittest.TestCase):
    def action(self) -> str:
        return ACTION.read_text(encoding="utf-8")

    def test_a_composite_action_with_its_inputs(self):
        action = self.action()
        self.assertIn("using: composite", action)
        for name, default in (("path", '"."'), ("comment", '"true"'), ("fail-on-drift", '"true"'),
                              ("python-version", '""')):
            with self.subTest(input=name):
                self.assertRegex(action, rf"\n  {name}:\n(    .*\n)*?    default: {re.escape(default)}\n")

    def test_it_runs_the_core_it_is_pinned_to(self):
        action = self.action()
        self.assertIn("CORE: ${{ github.action_path }}/../../..", action)
        self.assertIn('"$CORE/scripts/brainrc.py" check --scope project', action)
        self.assertIn('"$CORE/scripts/check_comment.py"', action)
        self.assertIn('BRAINRC_HOME="$(mktemp -d', action)

    def test_inputs_reach_the_shell_only_through_env(self):
        runs = re.findall(r"run: \|\n((?:        .*\n)+)", self.action())
        self.assertEqual(len(runs), 3)
        for run in runs:
            self.assertNotIn("${{", run)

    def test_it_finds_its_own_comment_by_the_marker(self):
        self.assertIn(f'startswith("{check_comment.MARKER}")', self.action())
        self.assertIn('select(.user.type == "Bot"', self.action())

    def test_actions_it_uses_are_pinned(self):
        refs = re.findall(r"^      uses: (\S+)", self.action(), re.MULTILINE)
        self.assertTrue(refs)
        for ref in refs:
            self.assertRegex(ref, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
