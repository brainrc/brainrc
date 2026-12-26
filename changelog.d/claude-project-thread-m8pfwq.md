---
bump: patch
---
- Sandbox tickets 038 and 039 and eval case `sandbox-036` grade Gatework's `/brainrc-work --next` (gatework #19).
- docs/gatework.md explains `--budget`; sandbox ticket 040 and eval case `sandbox-037` grade a run budget stop (gatework #20).
- docs/post-deliver.md designs the `measure` phase; sandbox ticket 041, its fixtures and eval cases `sandbox-038` to `040` grade met, missed and inconclusive (gatework #18).
- docs/gatework.md says how stacked PRs merge and how a run's last records reach main (gatework #21).
- `brainrc eval --pack DIR` runs a pack's task cases (`evals/tasks.toml`) on a model command with and without the pack, and reports success, token and cost deltas, with `--json` for the pack registry (#302). examples/pack-acme ships two task cases.
