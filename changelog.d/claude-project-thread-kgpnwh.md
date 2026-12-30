---
bump: patch
---
- The `risk` workflow runs again: it moves from `pull_request_target`, which GitHub restricts on
  public repos by default and which ended every run in a startup failure, to `pull_request`. It
  still grades with the base commit's `brainrc risk` and never runs the PR's code; a fork's PR is
  graded but not labelled (#419).
- `scripts/risk_pr.py` reads the repo's `allow_auto_merge` setting and, while it is off, gives that
  as the reason every PR waits for a person; the run summary shows it.
- The PR files check fails a PR that edits a workflow, an action or `scripts/risk_pr.py` unless it
  carries `risk:high`. On `pull_request` a PR runs its own copy of every workflow, this check
  included, so it catches a workflow that stops labelling by mistake, not a deliberate change, and
  nothing may trust the label until labelling moves to a run only main's copy controls.
