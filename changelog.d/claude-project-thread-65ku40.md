---
bump: patch
---
- `brainrc risk` grades a diff low, medium or high with its reasons, from one table of path classes
  in `brainrc/risk.py`: hooks, guard rules, install, CI and release, secrets and the pack schema are
  high; dependencies and other code are medium; docs, tests and examples are low. A pack's `[guard]`
  rules or a new credential file make a diff high; a large diff or one that takes tests out is at
  least medium. `--json` for CI and Gatework, `--table` to print the table (#417).
