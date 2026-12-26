"""The check action (#326): `brainrc check` on a pull request, with its drift and the PR's permission
changes in one comment that it keeps current. No YAML parser in the stdlib, so the action is read
as text, as tests/test_validate_pack_action.py does."""

import json
import os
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
    entry = {
        "git": "https://github.com/acme/agent-pack.git",
        "ref": "v1",
        "commit": "a" * 40,
        "files": {"skills/acme-deploy/SKILL.md": "sha256:" + "0" * 64},
        "permissions": perms,
    }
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
        body = check_comment.render(
            "In sync with brainrc.lock.\n",
            0,
            lock(tools=["Bash(git status)"]),
            lock(tools=["Bash(git status)", "Bash(curl|sh)"], domains=["acme.test"]),
        )
        self.assertIn("#### Permissions this PR widens", body)
        self.assertIn("| `acme` | added (widens) | tool | `Bash(curl\\|sh)` |", body)
        self.assertIn("| `acme` | added (widens) | domain | `acme.test` |", body)

    def test_a_removed_deny_rule_widens(self):
        body = check_comment.render("In sync with brainrc.lock.\n", 0, lock(tools=["claude deny Bash(rm:*)"]), lock())
        self.assertIn("#### Permissions this PR widens", body)
        self.assertIn("| `acme` | removed (widens) | tool | `claude deny Bash(rm:*)` |", body)

    def test_the_first_lock_lists_every_permission_as_added(self):
        body = check_comment.render(
            "In sync with brainrc.lock.\n", 0, check_comment.NO_LOCK, lock(tools=["Bash(curl x)"])
        )
        self.assertIn("The base branch has no brainrc.lock", body)
        self.assertIn("| `acme` | added (widens) | tool | `Bash(curl x)` |", body)

    def test_an_unknown_base_shows_no_permissions(self):
        self.assertEqual(
            check_comment.render("In sync with brainrc.lock.\n", 0, None, lock(tools=["Bash(curl x)"])), ""
        )

    def test_a_long_list_is_cut(self):
        out = "".join(f"DRIFT f{i}: differs\n" for i in range(60))
        body = check_comment.render(out, 1, None, None)
        self.assertIn("- 10 more in the job's log", body)
        self.assertNotIn("f55", body)

    def run_script(self, tmp: Path, *args: str) -> str:
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts/check_comment.py"), *args, "--output", str(tmp / "out.txt")],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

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
            out = self.run_script(
                tmp, "--head-lock", str(tmp / "head.lock"), "--base-lock", str(tmp / "base.lock"), "--exit", "0"
            )
            self.assertIn("#### Permissions this PR widens", out)
            self.assertIn("| `acme` | added (widens) | tool | `Bash(curl x)` |", out)
            self.assertNotIn("Bash(git status)", out)
            first = self.run_script(
                tmp, "--head-lock", str(tmp / "head.lock"), "--base-lock", str(tmp / "none.lock"), "--exit", "0"
            )
            self.assertIn("The base branch has no brainrc.lock", first)
            self.assertIn("| `acme` | added (widens) | tool | `Bash(git status)` |", first)

    def test_an_unreadable_lock_is_a_note_not_a_silent_skip(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "out.txt").write_text("In sync with brainrc.lock.\n", encoding="utf-8")
            (tmp / "base.lock").write_text('{"version": 2}', encoding="utf-8")
            (tmp / "head.lock").write_text(lock_text(tools=["Bash(curl x)"]), encoding="utf-8")
            out = self.run_script(
                tmp, "--head-lock", str(tmp / "head.lock"), "--base-lock", str(tmp / "base.lock"), "--exit", "0"
            )
            self.assertIn("> couldn't read the base branch's brainrc.lock", out)
            self.assertNotIn("#### Permissions", out)


class MarkerTest(unittest.TestCase):
    def test_each_folder_has_its_own_marker(self):
        self.assertEqual(check_comment.MARKER, "<!-- brainrc-check . -->")
        self.assertEqual(check_comment.marker(""), check_comment.MARKER)
        self.assertEqual(check_comment.marker("services/a/"), "<!-- brainrc-check services/a -->")
        self.assertEqual(check_comment.marker("a--b"), "<!-- brainrc-check a-%2Db -->")
        body = check_comment.render(DRIFT, 1, None, None, mark=check_comment.marker("services/a"))
        self.assertTrue(body.startswith("<!-- brainrc-check services/a -->\n"))


FAKE_GH = r"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
log = open(os.environ["FAKE_LOG"], "a", encoding="utf-8")
if args[:2] == ["api", "user"]:
    if os.environ.get("FAKE_LOGIN"):
        print(os.environ["FAKE_LOGIN"])
        sys.exit(0)
    # gh 2.89 on an HTTP error: the error's body on stdout, --jq skipped, exit 1
    print('{"message":"Resource not accessible by integration","status":"403"}')
    sys.exit(1)
if "-X" in args:
    log.write("PATCH " + args[args.index("-X") + 2].rsplit("/", 1)[1] + "\n")
elif "-f" in args:
    log.write("POST\n")
else:  # the comment lookup: the action's jq filter, in Python
    me, mark = os.environ["ME"], os.environ["MARKER"]
    for c in json.loads(os.environ["FAKE_COMMENTS"]):
        mine = c["user"]["login"] == me if me else c["user"]["type"] == "Bot"
        if mine and c["body"].startswith(mark):
            print(c["id"])
"""

FAKE_GIT = """#!/bin/sh
case "$*" in *rev-parse*) echo "$FAKE_PREFIX" ;; *) exit 1 ;; esac
"""


@unittest.skipIf(
    sys.platform == "win32", "Windows runs no POSIX script from PATH, and the fake gh and git are POSIX scripts"
)
class CommentStepTest(unittest.TestCase):
    """Runs the action's comment step in bash with a fake gh and git on PATH (#492 review)."""

    def step(self) -> str:
        action = ACTION.read_text(encoding="utf-8")
        runs = re.findall(r"run: \|\n((?:        .*\n)+)", action)
        [run] = [r for r in runs if "gh api user" in r]
        return "".join(line[8:] for line in run.splitlines(keepends=True))

    def run_step(self, comments: list[dict], login: str = "", prefix: str = "") -> list[str]:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            for name, text in (("gh", FAKE_GH), ("git", FAKE_GIT)):
                (bin_dir / name).write_text(text, encoding="utf-8")
                (bin_dir / name).chmod(0o755)
            (tmp / "brainrc-check.txt").write_text(DRIFT, encoding="utf-8")
            (tmp / "script.sh").write_text(self.step(), encoding="utf-8")
            env = {
                "PATH": f"{bin_dir}{os.pathsep}{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
                "RUNNER_TEMP": str(tmp),
                "CORE": str(ROOT),
                "PROJECT": str(tmp),
                "CODE": "1",
                "REPO": "acme/repo",
                "PR": "7",
                "BASE_REF": "main",
                "SHA": "abc123",
                "FAKE_LOG": str(tmp / "log"),
                "FAKE_LOGIN": login,
                "FAKE_PREFIX": prefix,
                "FAKE_COMMENTS": json.dumps(comments),
            }
            # how GitHub runs a composite step with `shell: bash`
            subprocess.run(
                ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(tmp / "script.sh")],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            return (tmp / "log").read_text(encoding="utf-8").split()

    def comment(self, id: int, login: str, kind: str, path: str = ".") -> dict:
        return {"id": id, "user": {"login": login, "type": kind}, "body": check_comment.marker(path) + "\n### x"}

    def test_the_default_token_updates_its_bot_comment(self):
        # /user is a 403 for GITHUB_TOKEN; its error body must not become the login
        log = self.run_step([self.comment(1, "acme-dev", "User"), self.comment(2, "github-actions[bot]", "Bot")])
        self.assertEqual(log, ["PATCH", "2"])

    def test_a_personal_token_updates_its_own_comment(self):
        log = self.run_step(
            [self.comment(2, "github-actions[bot]", "Bot"), self.comment(3, "acme-ci", "User")], login="acme-ci"
        )
        self.assertEqual(log, ["PATCH", "3"])

    def test_another_folders_comment_is_left_alone(self):
        log = self.run_step([self.comment(2, "github-actions[bot]", "Bot", path=".")], prefix="services/a/")
        self.assertEqual(log, ["POST"])


class ActionTest(unittest.TestCase):
    def action(self) -> str:
        return ACTION.read_text(encoding="utf-8")

    def test_a_composite_action_with_its_inputs(self):
        action = self.action()
        self.assertIn("using: composite", action)
        for name, default in (
            ("path", '"."'),
            ("comment", '"true"'),
            ("fail-on-drift", '"true"'),
            ("python-version", '""'),
        ):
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
        self.assertIn("startswith(env.MARKER)", action)
        self.assertIn('if env.ME != "" then .user.login == env.ME else .user.type == "Bot" end', action)

    def test_the_base_lock_is_passed_whenever_the_base_was_fetched(self):
        action = self.action()
        fetched = action[action.index("if git fetch") : action.index("        fi\n", action.index("if git fetch"))]
        self.assertIn('args+=(--base-lock "$base")', fetched)

    def test_actions_it_uses_are_pinned(self):
        refs = re.findall(r"^      uses: (\S+)", self.action(), re.MULTILINE)
        self.assertTrue(refs)
        for ref in refs:
            self.assertRegex(ref, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
