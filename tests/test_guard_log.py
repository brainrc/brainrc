"""The guard decision log and `brainrc guard stats` (#408): what a decision writes, what it never
writes (the whole command, a secret), rotation, turning it off, and the counts."""

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from support import rmtree

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brainrc import guardlog  # noqa: E402

HOOKS = Path(__file__).resolve().parent.parent / "overrides" / "claude" / "hooks"
CURSOR_GUARD = HOOKS.parent.parent / "cursor" / "hooks" / "guard.py"
sys.path.insert(0, str(HOOKS))
import guard_common  # noqa: E402

TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


class LogCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.env = {**os.environ, "BRAINRC_HOME": str(self.home), "BRAINRC_GUARD_LOG": "1"}
        self.env.pop("BRAINRC_GUARD_HARNESS", None)

    def tearDown(self):
        rmtree(self.home)

    def hook(self, script: str, payload: dict, guard: Path | None = None) -> str:
        run = subprocess.run(
            [sys.executable, str(guard or HOOKS / script)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=30,
            env=self.env,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def entries(self) -> list[dict]:
        path = self.home / "guard-log.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class HookLogTest(LogCase):
    def test_an_ask_logs_its_rule_and_match_never_the_command(self):
        command = f"git push https://x:{TOKEN}@github.com/acme/app.git HEAD:main"
        self.hook("guard_outward.py", {"tool_name": "Bash", "tool_input": {"command": command}})
        (entry,) = self.entries()
        self.assertEqual((entry["decision"], entry["rule"], entry["harness"]), ("ask", "git-push", "claude"))
        self.assertEqual(entry["match"], "git push")
        self.assertNotIn(TOKEN, (self.home / "guard-log.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(set(entry), {"time", "harness", "rule", "decision", "repo", "match"})

    def test_a_secret_in_a_matched_fragment_is_dropped(self):
        command = f"gh api -X POST repos/acme/app/issues -f body={TOKEN}"
        self.hook("guard_outward.py", {"tool_name": "Bash", "tool_input": {"command": command}})
        text = (self.home / "guard-log.jsonl").read_text(encoding="utf-8")
        self.assertIn('"rule": "gh-api-write"', text)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("a1B2c3", text)

    def test_a_secret_file_read_logs_the_file_name_only(self):
        self.hook("guard_secrets.py", {"tool_name": "Read", "tool_input": {"file_path": "/srv/app/.env"}})
        (entry,) = self.entries()
        self.assertEqual((entry["decision"], entry["rule"], entry["match"]), ("ask", "secret-file-read", ".env"))

    def test_secret_content_logs_the_kind_never_the_value(self):
        self.hook(
            "guard_secrets.py",
            {"tool_name": "Write", "tool_input": {"file_path": "notes.md", "content": f"token = {TOKEN}"}},
        )
        (entry,) = self.entries()
        self.assertEqual(entry["rule"], "secret-content")
        self.assertNotIn(TOKEN, json.dumps(entry))

    def test_no_decision_logs_nothing(self):
        self.hook("guard_outward.py", {"tool_name": "Bash", "tool_input": {"command": "git status"}})
        self.assertEqual(self.entries(), [])

    def test_the_log_rotates_past_a_megabyte(self):
        (self.home / "guard-log.jsonl").write_text("x" * (guard_common.LOG_MAX_BYTES + 1), encoding="utf-8")
        self.hook("guard_outward.py", {"tool_name": "Bash", "tool_input": {"command": "git push origin x"}})
        self.assertEqual(len(self.entries()), 1)
        self.assertGreater((self.home / "guard-log.jsonl.1").stat().st_size, guard_common.LOG_MAX_BYTES)

    def test_off_by_environment_or_setting(self):
        payload = {"tool_name": "Bash", "tool_input": {"command": "git push origin x"}}
        self.env["BRAINRC_GUARD_LOG"] = "0"
        self.assertIn('"ask"', self.hook("guard_outward.py", payload))
        self.env["BRAINRC_GUARD_LOG"] = "1"
        (self.home / "guard-rules.json").write_text(json.dumps({"version": 1, "log": False, "rules": []}))
        self.assertIn('"ask"', self.hook("guard_outward.py", payload))
        self.assertEqual(self.entries(), [])

    def test_an_unwritable_log_never_breaks_the_hook(self):
        (self.home / "guard-log.jsonl").mkdir()
        out = self.hook("guard_outward.py", {"tool_name": "Bash", "tool_input": {"command": "git push origin x"}})
        self.assertIn('"ask"', out)

    def test_another_harness_is_named_by_its_adapter(self):
        self.hook(
            "",
            {"hook_event_name": "beforeShellExecution", "command": "git push origin x", "cwd": str(self.home)},
            guard=CURSOR_GUARD,
        )
        (entry,) = self.entries()
        self.assertEqual((entry["harness"], entry["rule"]), ("cursor", "git-push"))


class FragmentTest(unittest.TestCase):
    def test_keeps_a_few_plain_words(self):
        self.assertEqual(guard_common.fragment("kubectl apply -f deploy.yaml"), "kubectl apply -f deploy.yaml")
        self.assertEqual(len(guard_common.fragment("a b c d e f g h i").split()), guard_common.FRAGMENT_WORDS)

    def test_drops_tokens_and_odd_words(self):
        for secret in (TOKEN, "sk-short1", "AKIAABCDEFGH", "Zm9vYmFyYmF6cXV4cXV1eDEyMzQ1", "pass=$(cat f)"):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, guard_common.fragment(f"curl {secret}"))


class StatsTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.saved = os.environ.get("BRAINRC_HOME")
        os.environ["BRAINRC_HOME"] = str(self.home)

    def tearDown(self):
        if self.saved is None:
            os.environ.pop("BRAINRC_HOME", None)
        else:
            os.environ["BRAINRC_HOME"] = self.saved
        rmtree(self.home)

    def write(self, name: str, entries: list) -> None:
        lines = [e if isinstance(e, str) else json.dumps(e) for e in entries]
        (self.home / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def stamp(self, days_ago: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days_ago * 86400))

    def test_counts_by_rule_decision_and_harness(self):
        self.write(
            "guard-log.jsonl.1", [{"time": self.stamp(1), "harness": "codex", "rule": "git-push", "decision": "ask"}]
        )
        self.write(
            "guard-log.jsonl",
            [
                {"time": self.stamp(0), "harness": "claude", "rule": "git-push", "decision": "ask"},
                {"time": self.stamp(0), "harness": "claude", "rule": "secret-file-read", "decision": "deny"},
                {"time": self.stamp(30), "harness": "claude", "rule": "git-push", "decision": "ask"},  # too old
                "not json",
                {"time": self.stamp(0), "decision": "maybe"},
            ],
        )
        report = guardlog.summary(guardlog.entries(7))
        self.assertEqual(report["total"], 3)
        self.assertEqual(report["decisions"], {"deny": 1, "ask": 2, "allow": 0})
        self.assertEqual(report["rules"][0]["rule"], "secret-file-read")  # denies first
        self.assertEqual(
            report["rules"][1],
            {"rule": "git-push", "decision": "ask", "count": 2, "harnesses": {"codex": 1, "claude": 1}},
        )

    def test_the_command_prints_a_table_or_json(self):
        self.write(
            "guard-log.jsonl", [{"time": self.stamp(0), "harness": "claude", "rule": "gh-pr", "decision": "ask"}]
        )
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(guardlog.cmd_stats(7), 0)
        self.assertIn("gh-pr", out.getvalue())
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(guardlog.cmd_stats(7, as_json=True), 0)
        self.assertEqual(json.loads(out.getvalue())["decisions"]["ask"], 1)

    def test_no_log_and_bad_days(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(guardlog.cmd_stats(7), 0)
            self.assertEqual(guardlog.cmd_stats(0), 2)
        self.assertIn("No guard decisions", out.getvalue())


if __name__ == "__main__":
    unittest.main()
