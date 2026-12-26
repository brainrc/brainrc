---
bump: patch
---
- Core evals in CI (#249): the `evals` workflow runs `evals/tasks.toml`, one-word questions on core's guard-rails, on a real model when a PR changes `rules/`, `skills/` or `agents/`, and fails when a case in `evals/ci-baseline.json` regresses. Each case also runs without the rules, as a control, and the summary names cases that pass either way.
- It skips with a notice until the repo sets the `BRAINRC_EVAL_MODEL`, `BRAINRC_EVAL_MAX_USD` and `BRAINRC_EVAL_USD_PER_MTOK` variables and environment `evals` holds the `BRAINRC_EVAL_ANTHROPIC_API_KEY` secret; that environment's required reviewer approves each run, since a PR's own code runs with the key. PRs from forks never run it.
- `scripts/evals.py ci` stops before any call when the run could cost more than the cap, refuses zero or non-finite prices and caps, and calls `.github/scripts/eval_model.py` by absolute path by default. `.github/scripts/` joins the ci-release high-risk class.
- Draft PRs skip the evals, so a run asks for approval once a PR is ready; the job runs Python with `-I`, and docs/evals.md says what to read before approving and the order to set it up in.
