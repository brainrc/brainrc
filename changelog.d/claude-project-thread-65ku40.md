---
bump: patch
---
- `brainrc risk` grades a diff low, medium or high with its reasons, from one table of path classes
  in `brainrc/risk.py`. High: hooks and their shipped copies and adapters, guard rules, what
  installs, applies and updates packs and from where, CI and release (with the templates people
  copy), secrets, the pack schema, and the tests of each. Medium: dependencies,
  shipped templates, other code and any test code a diff adds or changes. Low: docs, examples
  and test data (only known data files, like JSON, YAML or TOML fixtures, stay low under tests). A pack's `[guard]` rules or a
  new credential file make a diff high; a large diff, a release bump above patch, or one that
  changes, takes out, skips or switches off existing tests, changes a test result, or ends the
  test run early, is at least medium. `--json` for CI and Gatework, `--table` to print
  the table (#417).
- `.github/CODEOWNERS` now names the maintainer for the high-risk paths only, one line for each
  pattern in `brainrc risk`'s high classes, and a test keeps the two in step (#418).
- A new `risk` workflow labels each pull request `risk:low`, `risk:medium` or `risk:high` with
  main's `brainrc risk`, on `pull_request_target` so only main's copy runs and no PR code does. It
  turns on squash auto-merge for a low-risk PR from the repo's owner that is ready, targets `main`
  and has no `needs-human` label, once `main` requires the `validate` check from GitHub Actions,
  and turns it off, failing closed, on any other outcome. The merge runs in a separate job whose
  `auto-merge` environment holds the `AUTO_MERGE_TOKEN`; without it the workflow only labels (#419).
- `release.yml` pushes the release commit and tag with a deploy key, `RELEASE_DEPLOY_KEY` in a
  `release` environment only `main` may use, so `main`'s ruleset can let the key bypass it instead
  of GitHub Actions. Without the key it pushes with `GITHUB_TOKEN` as before. A tag for the version
  that isn't on the commit that set `VERSION` stops the release (#419).
  The dist and Homebrew jobs build from the release commit's SHA, not the tag by name.
- `validate` runs the tests through `scripts/check_test_run.py`, which fails unless unittest
  reported the whole run passing, with at least the base commit's test count less the tests the
  diff takes out, so a test file that exits at import or empties the suite can't pass (#419).
- `brainrc risk` keeps docs low only for plain prose and images: a line of any low Markdown file
  with code in any form (a fence, an indented block, inline code), an HTML tag, a URL or a
  command, any edit inside a code block, or a docs file that isn't Markdown, is medium, so a new
  install command in the README gets a person's review.
