"""The check action (#326): `brainrc check` on a pull request, with its drift and the PR's permission
changes in one comment that it keeps current. No YAML parser in the stdlib, so the action is read
as text, as tests/test_validate_pack_action.py does."""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACTION = ROOT / ".github/actions/check/action.yml"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import check_comment  # noqa: E402
from brainrc import lock as lockfile  # noqa: E402


def lock_text(**perms) -> str:
    """A brainrc.lock as brainrc writes it, with one pack, acme, granting perms."""
    entry = {"git": "https://github.com/acme/agent-pack.git", "ref": "v1", "commit": "a" * 40,
             "files": {"skills/acme-deploy/SKILL.md": "sha256:" + "0" * 64}, "permissions": perms}
    return lockfile.dumps(lockfile.new_lock("project", {"acme": entry}))


def lock(**perms) -> dict:
    """That lock read back as the check action reads it."""
    return lockfile.loads(lock_text(**perms))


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
        self.assertIn("| `acme` | added (widens) | tool | `Bash(curl\\|sh)` |", body)
        self.assertIn("| `acme` | added (widens) | domain | `acme.test` |", body)

    def test_a_removed_deny_rule_widens(self):
        body = check_comment.render("In sync with brainrc.lock.\n", 0, lock(tools=["claude deny Bash(rm:*)"]), lock())
        self.assertIn("#### Permissions this PR widens", body)
        self.assertIn("| `acme` | removed (widens) | tool | `claude deny Bash(rm:*)` |", body)

    def test_the_first_lock_lists_every_permission_as_added(self):
        body = check_comment.render("In sync with brainrc.lock.\n", 0, check_comment.NO_LOCK, lock(tools=["Bash(curl x)"]))
        self.assertIn("The base branch has no brainrc.lock", body)
        self.assertIn("| `acme` | added (widens) | tool | `Bash(curl x)` |", body)

    def test_an_unknown_base_shows_no_permissions(self):
        self.assertEqual(check_comment.render("In sync with brainrc.lock.\n", 0, None, lock(tools=["Bash(curl x)"])), "")

    def test_a_long_list_is_cut(self):
        out = "".join(f"DRIFT f{i}: differs\n" for i in range(60))
        body = check_comment.render(out, 1, None, None)
        self.assertIn("- 10 more in the job's log", body)
        self.assertNotIn("f55", body)

    def run_script(self, tmp: Path, *args: str) -> str:
        return subprocess.run([sys.executable, str(ROOT / "scripts/check_comment.py"), *args, "--output",
                               str(tmp / "out.txt")], capture_output=True, text=True, check=True).stdout

    def test_the_script_reads_files(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "out.txt").write_text(DRIFT, encoding="utf-8")
            (tmp / "head.lock").write_text(lock_text(), encoding="utf-8")
            out = self.run_script(tmp, "--head-lock", str(tmp / "head.lock"), "--exit", "1")
            self.assertIn("1 difference", out)
            self.assertNotIn("Permissions", out)

    def test_the_script_reads_real_locks_and_shows_the_permission_table(self):
        # #492 review: the locks are TOML as brainrc writes them, not JSON
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "out.txt").write_text("In sync with brainrc.lock.\n", encoding="utf-8")
            (tmp / "base.lock").write_text(lock_text(tools=["Bash(git status)"]), encoding="utf-8")
            (tmp / "head.lock").write_text(lock_text(tools=["Bash(git status)", "Bash(curl x)"]), encoding="utf-8")
            out = self.run_script(tmp, "--head-lock", str(tmp / "head.lock"), "--base-lock", str(tmp / "base.lock"),
                                  "--exit", "0")
            self.assertIn("#### Permissions this PR widens", out)
            self.assertIn("| `acme` | added (widens) | tool | `Bash(curl x)` |", out)
            self.assertNotIn("Bash(git status)", out)
            first = self.run_script(tmp, "--head-lock", str(tmp / "head.lock"), "--base-lock", str(tmp / "none.lock"),
                                    "--exit", "0")
            self.assertIn("The base branch has no brainrc.lock", first)
            self.assertIn("| `acme` | added (widens) | tool | `Bash(git status)` |", first)

    def test_an_unreadable_lock_is_a_note_not_a_silent_skip(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "out.txt").write_text("In sync with brainrc.lock.\n", encoding="utf-8")
            (tmp / "base.lock").write_text('{"version": 2}', encoding="utf-8")
            (tmp / "head.lock").write_text(lock_text(tools=["Bash(curl x)"]), encoding="utf-8")
            out = self.run_script(tmp, "--head-lock", str(tmp / "head.lock"), "--base-lock", str(tmp / "base.lock"),
                                  "--exit", "0")
            self.assertIn("> couldn't read the base branch's brainrc.lock", out)
            self.assertNotIn("#### Permissions", out)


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

    def test_it_finds_its_own_comment_by_the_marker_and_its_token(self):
        # #492 review: a personal token posts as a person, so its own comment is the token's login
        action = self.action()
        self.assertIn(f'startswith("{check_comment.MARKER}")', action)
        self.assertIn('export ME="$(gh api user --jq .login 2>/dev/null || true)"', action)
        self.assertIn('if env.ME != "" then .user.login == env.ME else .user.type == "Bot" end', action)

    def test_the_base_lock_is_passed_whenever_the_base_was_fetched(self):
        action = self.action()
        fetched = action[action.index('if git fetch'):action.index("        fi\n", action.index('if git fetch'))]
        self.assertIn('args+=(--base-lock "$base")', fetched)

    def test_actions_it_uses_are_pinned(self):
        refs = re.findall(r"^      uses: (\S+)", self.action(), re.MULTILINE)
        self.assertTrue(refs)
        for ref in refs:
            self.assertRegex(ref, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
