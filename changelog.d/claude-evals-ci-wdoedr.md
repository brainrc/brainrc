---
bump: patch
---
- Core evals in CI (#249): the `evals` workflow runs `evals/tasks.toml`, one-word questions on core's guard-rails, on a real model when a PR changes `rules/`, `skills/` or `agents/`, and fails when a case in `evals/ci-baseline.json` regresses. It skips with a notice until the repo sets the `BRAINRC_EVAL_ANTHROPIC_API_KEY` secret and the `BRAINRC_EVAL_MODEL`, `BRAINRC_EVAL_MAX_USD` and `BRAINRC_EVAL_USD_PER_MTOK` variables, and `scripts/evals.py ci` stops before any call when the run could cost more than the cap.
