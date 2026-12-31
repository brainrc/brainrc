#!/usr/bin/env python3
"""The risk workflow's decision (E35, #419): may this pull request auto-merge?

.github/workflows/risk.yml runs it from the base commit's checkout, never the PR's, with:
  VERDICT     brainrc risk --json for the PR's head commit
  PR          the PR as GET repos/{repo}/pulls/{n} returns it now (labels, draft, head, base)
  PERMISSION  the author's permission on the repo (admin, maintain, write, read, none)
  REPO        owner/name
  DEFAULT     the repo's default branch
  RULES       GET repos/{repo}/rules/branches/{default}: the rules in force there
  SETTINGS    {"allow_auto_merge": the repo's autoMergeAllowed, from GraphQL}
It prints `enable` or `skip: <reason>` and exits 0. A PR auto-merges only when the repo allows
auto-merge at all (its allow_auto_merge setting; while that is off, it is the reason every PR
gives), the PR is open, not a draft, has no needs-human label, comes from a branch of this repo
(never a fork), targets the default branch, its author is an admin (the owner, or an agent working
as the owner), the verdict is low and is for the PR's current head, and the default branch requires
the `validate` check from the GitHub Actions app, so GitHub waits for green instead of merging at
once and a status that something else posts can't stand in for it.
"""

from __future__ import annotations

import json
import sys

NEEDS_HUMAN = "needs-human"
REQUIRED_CHECK = "validate"
GITHUB_ACTIONS_APP = 15368  # the integration_id that pins a required check to GitHub Actions


def required_checks(rules: list) -> set[str]:
    """The checks the rules require, each pinned to the GitHub Actions app."""
    found = set()
    for rule in rules if isinstance(rules, list) else []:
        if isinstance(rule, dict) and rule.get("type") == "required_status_checks":
            for check in (rule.get("parameters") or {}).get("required_status_checks") or []:
                if (
                    isinstance(check, dict)
                    and isinstance(check.get("context"), str)
                    and check.get("integration_id") == GITHUB_ACTIONS_APP
                ):
                    found.add(check["context"])
    return found


def decide(verdict: dict, pr: dict, permission: str, repo: str, default: str, rules: list, settings: dict) -> str:
    allowed = settings.get("allow_auto_merge") if isinstance(settings, dict) else None
    if allowed is False:
        return "skip: the repo has auto-merge turned off (allow_auto_merge is false), so a person merges every PR"
    if allowed is not True:
        return "skip: the repo's settings don't say whether auto-merge is allowed"
    labels = {lb.get("name") for lb in pr.get("labels") or [] if isinstance(lb, dict)}
    head, base = pr.get("head") or {}, pr.get("base") or {}
    if pr.get("state") != "open":
        return "skip: the PR isn't open"
    if pr.get("draft"):
        return "skip: the PR is a draft"
    if NEEDS_HUMAN in labels:
        return f"skip: it has the {NEEDS_HUMAN} label"
    if (head.get("repo") or {}).get("full_name") != repo:
        return "skip: it comes from a fork"
    if base.get("ref") != default:
        return f"skip: it targets {base.get('ref')}, not {default}"
    if permission != "admin":
        return "skip: its author isn't one of the repo's owners"
    if verdict.get("level") != "low":
        return f"skip: its risk is {verdict.get('level')}"
    if not head.get("sha") or verdict.get("head") != head.get("sha"):
        return "skip: the grade is for an older commit"
    if REQUIRED_CHECK not in required_checks(rules):
        return (
            f"skip: {default} doesn't require the {REQUIRED_CHECK} check from GitHub Actions, "
            "so GitHub could merge without it"
        )
    return "enable"


def main(argv: list[str]) -> int:
    if len(argv) != 8:
        print(__doc__, file=sys.stderr)
        return 2

    def load(path: str):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    verdict_file, pr_file, permission, repo, default, rules_file, settings_file = argv[1:]
    print(
        decide(
            load(verdict_file), load(pr_file), permission.strip(), repo, default, load(rules_file), load(settings_file)
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
