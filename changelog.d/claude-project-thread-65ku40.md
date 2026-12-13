---
bump: patch
---
- `brainrc risk` grades a diff low, medium or high with its reasons, from one table of path classes
  in `brainrc/risk.py`: hooks, guard rules, install, CI and release, secrets and the pack schema are
  high; dependencies and other code are medium; docs, tests and examples are low. A pack's `[guard]`
  rules or a new credential file make a diff high; a large diff or one that takes tests out is at
  least medium. `--json` for CI and Gatework, `--table` to print the table (#417).
- `.github/CODEOWNERS` now names the maintainer for the high-risk paths only, one line for each
  pattern in `brainrc risk`'s high classes, and a test keeps the two in step (#418).
- A new `risk` workflow labels each pull request `risk:low`, `risk:medium` or `risk:high`, grading
  it with the base commit's `brainrc risk`, and turns on squash auto-merge for a low-risk PR from
  the repo's owner that is ready, targets `main` and has no `needs-human` label, once `main`
  requires the `validate` check. It needs the `AUTO_MERGE_TOKEN` secret to merge; without it the
  workflow only labels (#419).
