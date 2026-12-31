"""The risk workflow (E35, #419): scripts/risk_pr.py's auto-merge decision, and risk.yml's shape.
In a repo that allows auto-merge, a low-risk PR from an owner with the validate check required
auto-merges; a high-risk, needs-human, fork, non-owner or draft PR doesn't, and while the repo's
auto-merge is off no PR does."""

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
ALLOWED = {"full_name": NAME, "allow_auto_merge": True}
OFF = "skip: the repo has auto-merge turned off (allow_auto_merge is false), so a person merges every PR"


def decide(verdict=LOW, pr=PR, permission="admin", rules=RULES, settings=ALLOWED, **changes) -> str:
    pr = copy.deepcopy(pr)
    for key, value in changes.items():
        pr[key] = value
    return risk_pr.decide(verdict, pr, permission, NAME, "main", rules, settings)


class DecideTest(unittest.TestCase):
    def test_a_low_risk_pr_from_an_owner_auto_merges(self):
        self.assertEqual(decide(), "enable")

    def test_repo_auto_merge_off_is_the_reason_to_skip(self):
        """While the repo's allow_auto_merge is false, even a PR that would otherwise merge waits,
        and the reason names the setting (factory pilot step 1). It comes first, so a draft or
        high-risk PR gives it too."""
        off = {"full_name": NAME, "allow_auto_merge": False}
        self.assertEqual(decide(settings=off), OFF)
        self.assertEqual(decide(settings=off, draft=True), OFF)
        self.assertEqual(decide(settings=off, verdict={"level": "high", "head": SHA}), OFF)
        for name, settings in {
            "field missing": {"full_name": NAME},
            "null": {"allow_auto_merge": None},
            "a string": {"allow_auto_merge": "true"},
            "not a dict": [],
        }.items():
            with self.subTest(settings=name):
                self.assertEqual(
                    decide(settings=settings), "skip: the repo's settings don't say whether auto-merge is allowed"
                )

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
                self.assertEqual(
                    risk_pr.decide({**verdict, "head": head}, pr, "admin", NAME, "main", RULES, ALLOWED), expected
                )

    def test_main_reads_files_and_prints_the_decision(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(rmtree, tmp, True)
        paths = []
        for name, data in (
            ("v", LOW),
            ("pr", PR),
            ("rules", RULES),
            ("repo", ALLOWED),
            ("off", {"allow_auto_merge": False}),
        ):
            (tmp / name).write_text(json.dumps(data), encoding="utf-8")
            paths.append(str(tmp / name))
        for settings, expected in ((paths[3], "enable\n"), (paths[4], OFF + "\n")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = risk_pr.main(["risk_pr.py", paths[0], paths[1], "admin\n", NAME, "main", paths[2], settings])
            self.assertEqual((code, out.getvalue()), (0, expected))


class WorkflowTest(unittest.TestCase):
    flow = (REPO / ".github/workflows/risk.yml").read_text(encoding="utf-8")

    def job(self, name: str) -> str:
        jobs = self.flow[self.flow.index("\njobs:") :]
        start = jobs.index(f"\n  {name}:")
        nxt = re.search(r"\n  [a-z-]+:\n", jobs[start + 1 :])
        return jobs[start : start + 1 + nxt.start()] if nxt else jobs[start:]

    def test_runs_on_pull_request_and_no_pr_code_runs(self):
        """GitHub restricts pull_request_target on public repos by default, so the workflow runs on
        pull_request and keeps the restriction. The job checks out the PR's base commit, never
        github.sha (on pull_request, the merge with the PR's code) or the PR's head, and reads the
        PR's commits only as git objects."""
        self.assertRegex(self.flow, r"(?m)^  pull_request:$")
        triggers = self.flow[self.flow.index("\non:") : self.flow.index("\npermissions:")]
        self.assertEqual(re.findall(r"(?m)^  ([a-z_]+):", triggers), ["pull_request"])
        self.assertNotIn("pull_request_target:", self.flow)
        self.assertIn("ref: ${{ github.event.pull_request.base.sha }}", self.flow)
        self.assertNotIn("${{ github.sha }}", self.flow)
        self.assertNotIn("pull_request.head.ref", self.flow)
        self.assertEqual(self.flow.count("actions/checkout@"), 1)
        self.assertNotRegex(self.flow, r"github\.event\.pull_request\.(title|body|head\.ref|head\.label)")

    def test_a_fork_is_graded_but_not_labelled(self):
        grade = self.job("grade")
        self.assertIn("FORK: ${{ github.event.pull_request.head.repo.full_name != github.repository }}", grade)
        label = grade[grade.index("- name: Label the PR") : grade.index("- name: Decide")]
        self.assertLess(label.index('if [ "$FORK" = true ]; then'), label.index("gh api"))

    def test_the_decision_reads_the_repo_setting_and_fails_safe(self):
        decide = self.job("grade").split("- name: Decide on auto-merge", 1)[1]
        self.assertIn("repository(owner: $owner, name: $name) { autoMergeAllowed }", decide)
        self.assertIn("--jq '{allow_auto_merge: .data.repository.autoMergeAllowed}'", decide)
        self.assertIn('"$RUNNER_TEMP/rules.json" "$RUNNER_TEMP/repo.json")"; then', decide)
        self.assertIn("decision=\"skip: the base commit's scripts/risk_pr.py couldn't decide\"", decide)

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
