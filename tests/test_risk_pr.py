"""The risk workflow (E35, #419): scripts/risk_pr.py's auto-merge decision, and risk.yml's shape.
A low-risk PR from an owner with the validate check required auto-merges; a high-risk, needs-human,
fork, non-owner or draft PR doesn't."""

import contextlib
import copy
import importlib.util
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

from support import rmtree

from test_risk import BASE, Repo

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("risk_pr", REPO / "scripts" / "risk_pr.py")
assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
risk_pr = importlib.util.module_from_spec(spec)
sys.modules["risk_pr"] = risk_pr
spec.loader.exec_module(risk_pr)

NAME = "acme/app"
SHA = "a" * 40
PR = {
    "state": "open",
    "draft": False,
    "labels": [{"name": "risk:low"}],
    "head": {"sha": SHA, "repo": {"full_name": NAME}},
    "base": {"ref": "main"},
}
RULES = [
    {
        "type": "required_status_checks",
        "parameters": {"required_status_checks": [{"context": "validate", "integration_id": 15368}]},
    }
]
LOW = {"level": "low", "head": SHA}


def decide(verdict=LOW, pr=PR, permission="admin", rules=RULES, **changes) -> str:
    pr = copy.deepcopy(pr)
    for key, value in changes.items():
        pr[key] = value
    return risk_pr.decide(verdict, pr, permission, NAME, "main", rules)


class DecideTest(unittest.TestCase):
    def test_a_low_risk_pr_from_an_owner_auto_merges(self):
        self.assertEqual(decide(), "enable")

    def test_anything_else_waits_for_a_person(self):
        fork = copy.deepcopy(PR["head"])
        fork["repo"] = {"full_name": "someone/app"}
        cases = {
            "medium": decide(verdict={"level": "medium", "head": SHA}),
            "high": decide(verdict={"level": "high", "head": SHA}),
            "needs-human": decide(labels=[{"name": "needs-human"}]),
            "draft": decide(draft=True),
            "closed": decide(state="closed"),
            "fork": decide(head=fork),
            "deleted fork": decide(head={"sha": SHA, "repo": None}),
            "other base": decide(base={"ref": "release/1"}),
            "older grade": decide(verdict={"level": "low", "head": "b" * 40}),
        }
        for permission in ("write", "maintain", "read", "none", ""):
            cases[f"permission {permission!r}"] = decide(permission=permission)
        for name, rules in {
            "no rules": [],
            "other check": [
                {
                    "type": "required_status_checks",
                    "parameters": {"required_status_checks": [{"context": "lint", "integration_id": 15368}]},
                }
            ],
            "not a list": {},
            "any app": [
                {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "validate"}]}}
            ],
            "another app": [
                {
                    "type": "required_status_checks",
                    "parameters": {"required_status_checks": [{"context": "validate", "integration_id": 1}]},
                }
            ],
        }.items():
            cases[name] = decide(rules=rules)
        for name, result in cases.items():
            with self.subTest(case=name):
                self.assertTrue(result.startswith("skip: "), result)

    def test_fixture_prs_end_to_end(self):
        """The acceptance fixture: a docs PR would auto-merge on green; a one-line hook change needs
        the maintainer."""
        for files, expected in (
            ({"docs/a.md": "a\n"}, "enable"),
            ({"overrides/claude/hooks/guard.py": "a = 2\n"}, "skip: its risk is high"),
        ):
            with self.subTest(files=list(files)):
                repo = Repo(self, BASE)
                verdict = repo.verdict(files)  # pyright: ignore[reportArgumentType] - test code: a wrong type fails the test
                head = repo.git("rev-parse", "HEAD").strip()
                pr = copy.deepcopy(PR)
                pr["head"]["sha"] = head
                self.assertEqual(risk_pr.decide({**verdict, "head": head}, pr, "admin", NAME, "main", RULES), expected)

    def test_main_reads_files_and_prints_the_decision(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(rmtree, tmp, True)
        paths = []
        for name, data in (("v", LOW), ("pr", PR), ("rules", RULES)):
            (tmp / name).write_text(json.dumps(data), encoding="utf-8")
            paths.append(str(tmp / name))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = risk_pr.main(["risk_pr.py", paths[0], paths[1], "admin\n", NAME, "main", paths[2]])
        self.assertEqual((code, out.getvalue()), (0, "enable\n"))


class WorkflowTest(unittest.TestCase):
    flow = (REPO / ".github/workflows/risk.yml").read_text(encoding="utf-8")

    def job(self, name: str) -> str:
        jobs = self.flow[self.flow.index("\njobs:") :]
        start = jobs.index(f"\n  {name}:")
        nxt = re.search(r"\n  [a-z-]+:\n", jobs[start + 1 :])
        return jobs[start : start + 1 + nxt.start()] if nxt else jobs[start:]

    def test_only_mains_copy_runs_and_no_pr_code_runs(self):
        """pull_request_target runs this file as main has it; the job checks out main, never the
        PR's head, and reads the PR's commits only as git objects."""
        self.assertRegex(self.flow, r"(?m)^  pull_request_target:$")
        self.assertNotRegex(self.flow, r"(?m)^  pull_request:$")
        self.assertIn("ref: ${{ github.sha }}", self.flow)
        self.assertNotIn("pull_request.head.ref", self.flow)
        self.assertEqual(self.flow.count("actions/checkout@"), 1)
        self.assertNotRegex(self.flow, r"github\.event\.pull_request\.(title|body|head\.ref|head\.label)")

    def test_least_privilege(self):
        self.assertRegex(self.flow, r"(?m)^permissions: \{\}$")
        granted = re.findall(r"(?m)^      ([a-z-]+): (read|write)", self.job("grade"))
        self.assertEqual(sorted(granted), [("contents", "read"), ("pull-requests", "write")])
        self.assertIn("permissions: {}", self.job("merge"))

    def test_grades_with_mains_code_and_defines_no_paths(self):
        self.assertIn('risk --base "$BASE_SHA" --head "$HEAD_SHA" --json', self.flow)
        self.assertIn("scripts/risk_pr.py", self.flow)
        self.assertNotRegex(self.flow, r"(?m)^\s+paths(-ignore)?:")

    def test_auto_merge_goes_off_first_and_stays_off_unless_enabled(self):
        grade = self.job("grade")
        self.assertLess(grade.index("--disable-auto"), grade.index("actions/checkout"))
        self.assertEqual(grade.count("--disable-auto"), 2)
        self.assertEqual(grade.count("set -euo pipefail # an API error fails the job"), 2)
        self.assertIn("if: always() && steps.decide.outputs.decision != 'enable'", grade)

    def test_only_the_merge_job_sees_the_token_and_it_checks_nothing_out(self):
        merge = self.job("merge")
        self.assertEqual(self.flow.count("secrets."), 1)
        self.assertIn("secrets.AUTO_MERGE_TOKEN", merge)
        self.assertIn("environment: auto-merge", merge)
        self.assertIn("if: needs.grade.outputs.decision == 'enable'", merge)
        self.assertNotIn("uses:", merge)
        self.assertIn('--auto --squash --match-head-commit "$HEAD_SHA"', merge)
        self.assertIn('GH_TOKEN="$MERGE_TOKEN"', merge)

    def test_actions_are_pinned_by_sha(self):
        for ref in re.findall(r"uses: (\S+)", self.flow):
            self.assertRegex(ref, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
