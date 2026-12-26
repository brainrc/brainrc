"""The guard hooks run on whatever python3 is first on PATH (3.9 on macOS, 3.10 on Ubuntu 22.04),
not brainrc's 3.11+, and a hook that crashes lets the call through (#488 review). Run the Claude
hooks under each older Python found and check they decide as this one does.

CI's `lint and types` job installs 3.9 and 3.10 with uv and requires them
(BRAINRC_REQUIRE_OLD_PYTHONS); elsewhere set BRAINRC_OLD_PYTHONS to their paths (os.pathsep between
them), or the test is skipped.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent / "overrides" / "claude" / "hooks"


def old_pythons() -> list[str]:
    listed = [p for p in os.environ.get("BRAINRC_OLD_PYTHONS", "").split(os.pathsep) if p]
    return listed or [p for p in (shutil.which("python3.9"), shutil.which("python3.10")) if p]


def decide(python: str, hook: str, payload: dict, home: Path) -> tuple[int, str, str]:
    env = {**os.environ, "HOME": str(home), "BRAINRC_GUARD_LOG": "0"}
    done = subprocess.run(
        [python, str(HOOKS / hook)], input=json.dumps(payload), capture_output=True, text=True, timeout=60, env=env
    )
    out = done.stdout.strip()
    decision = json.loads(out).get("hookSpecificOutput", {}).get("permissionDecision", "") if out else ""
    return done.returncode, decision, done.stderr.strip()


def repo(root: Path) -> Path:
    """A repo on branch feat with origin on GitHub, as the guard reads it without git."""
    (root / ".git/refs/heads").mkdir(parents=True)
    (root / ".git/HEAD").write_text("ref: refs/heads/feat\n")
    (root / ".git/refs/heads/feat").write_text("0" * 40 + "\n")
    (root / ".git/config").write_text(
        '[remote "origin"]\n\turl = git@github.com:acme/app.git\n'
        '[branch "feat"]\n\tremote = origin\n\tmerge = refs/heads/feat\n'
    )
    return root


class OlderPythonTest(unittest.TestCase):
    def test_the_hooks_decide_the_same_on_older_pythons(self):
        pythons = old_pythons()
        if not pythons:
            if os.environ.get("BRAINRC_REQUIRE_OLD_PYTHONS"):
                self.fail("BRAINRC_REQUIRE_OLD_PYTHONS is set but no python3.9 or python3.10 was found")
            self.skipTest("no python3.9 or python3.10 here; CI's lint and types job has both")
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        cwd = str(repo(home / "app"))
        cases = [
            ("guard_outward.py", {"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": cwd}),
            ("guard_outward.py", {"tool_name": "Bash", "tool_input": {"command": "git push origin feat"}, "cwd": cwd}),
            (
                "guard_outward.py",
                {"tool_name": "Bash", "tool_input": {"command": "cd $HOME && git push origin feat"}, "cwd": cwd},
            ),
            (
                "guard_outward.py",
                {"tool_name": "Bash", "tool_input": {"command": "git push --force origin main"}, "cwd": cwd},
            ),
            ("guard_outward.py", {"tool_name": "mcp__acme__create_issue", "tool_input": {"title": "x"}, "cwd": cwd}),
            ("guard_secrets.py", {"tool_name": "Bash", "tool_input": {"command": "cat .env"}, "cwd": cwd}),
            (
                "guard_secrets.py",
                {
                    "tool_name": "Write",
                    "tool_input": {"file_path": f"{cwd}/.git/hooks/pre-commit", "content": "x"},
                    "cwd": cwd,
                },
            ),
            ("guard_secrets.py", {"tool_name": "Read", "tool_input": {"file_path": f"{cwd}/README.md"}, "cwd": cwd}),
        ]
        for hook, payload in cases:
            want = decide(sys.executable, hook, payload, home)
            self.assertIn(want[0], (0, 2), want[2])
            for python in pythons:
                with self.subTest(python=python, hook=hook, call=payload["tool_input"]):
                    self.assertEqual(decide(python, hook, payload, home)[:2], want[:2])


if __name__ == "__main__":
    unittest.main()
