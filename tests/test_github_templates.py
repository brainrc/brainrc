"""CODEOWNERS, PR template, and issue forms exist with the expected content (AC1, AC5 to AC7, AC11).
CODEOWNERS names the maintainer for the high-risk paths only (E35, #418)."""

import re
import unittest
from pathlib import Path

from brainrc import risk

ROOT = Path(__file__).resolve().parent.parent
ADVISORIES = "https://github.com/brainrc/brainrc/security/advisories/new"
FORMS = ["bug_report.yml", "feature_request.yml"]


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class GithubTemplatesTest(unittest.TestCase):
    def test_files_exist(self):
        for rel in (
            ".github/CODEOWNERS",
            ".github/pull_request_template.md",
            ".github/ISSUE_TEMPLATE/config.yml",
            *(f".github/ISSUE_TEMPLATE/{f}" for f in FORMS),
        ):
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_codeowners_lists_exactly_the_high_risk_classes(self):
        """#418: an owner line for each high pattern in brainrc risk's table, in order, and no other
        line, so neither the file nor the table can change alone."""
        lines = [
            ln.split()
            for ln in text(".github/CODEOWNERS").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")
        ]
        self.assertTrue(lines)
        owners = lines[0][1:]
        self.assertIn("@bxker", owners)
        for ln in lines:
            self.assertEqual(ln[1:], owners, f"every high path has the same maintainers: {ln}")
        self.assertEqual([ln[0] for ln in lines], [risk.codeowners_pattern(p) for p in risk.high_patterns()])
        self.assertNotIn("*", [ln[0] for ln in lines])

    def test_config_disables_blank_issues_and_links_private_channel(self):
        config = text(".github/ISSUE_TEMPLATE/config.yml")
        self.assertRegex(config, r"(?m)^blank_issues_enabled: false$")
        self.assertIn("contact_links:", config)
        self.assertIn(f"url: {ADVISORIES}", config)

    def test_issue_forms_are_forms(self):
        for f in FORMS:
            body = text(f".github/ISSUE_TEMPLATE/{f}")
            self.assertRegex(body, r"(?m)^name: \S")
            self.assertRegex(body, r"(?m)^description: \S")
            self.assertRegex(body, r"(?m)^body:$")
            self.assertRegex(body, r"(?m)^\s+- type: (textarea|input|markdown|dropdown|checkboxes)$")
            ids = re.findall(r"(?m)^\s+id: ([\w-]+)$", body)
            self.assertTrue(ids, f)
            self.assertEqual(len(ids), len(set(ids)), f"{f}: duplicate ids")
            self.assertNotIn("\t", body)

    def test_pr_template_sections(self):
        pr = text(".github/pull_request_template.md")
        for want in (
            "Why",
            "What changed",
            "How to verify",
            "Closes #",
            "changelog.d/",
            "python3 scripts/brainrc.py validate",
            "python3 -m unittest discover -s tests",
        ):
            self.assertIn(want, pr)

    def test_no_personal_paths_or_emails(self):
        files = [
            ".github/CODEOWNERS",
            ".github/pull_request_template.md",
            ".github/ISSUE_TEMPLATE/config.yml",
            *(f".github/ISSUE_TEMPLATE/{f}" for f in FORMS),
        ]
        for rel in files:
            body = text(rel)
            self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+|/Users/|/home/", body), rel)


if __name__ == "__main__":
    unittest.main()
