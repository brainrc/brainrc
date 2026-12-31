---
bump: patch
---
- CI's `lint and types` job checks the workflows with actionlint, and the workflows and actions with
  `zizmor --offline`, both pinned, because three PRs needed review rounds on workflow security and nothing checked it.
  The test job's checkout no longer keeps the token (`persist-credentials: false`). The release
  checkout keeps it, since the push without the deploy key needs it, and `docs.yml` keeps its
  `workflow_run` trigger; both say why in a `# zizmor: ignore[...]`. `check_pr.py` fails a bare
  `# zizmor: ignore`, as it does a bare `# noqa` (#508).
