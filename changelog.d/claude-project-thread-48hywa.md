---
bump: patch
---
- Packs ship evals: `scripts/evals.py check <project> <pack | cases folder | case>` grades every
  case in a pack's `evals/cases/` (or a folder) that has a run, skipping the rest, and
  `evals.py triggers --pack <dir>` scores a pack's `evals/triggers.toml` with its skills in the
  prompt, enabled or not. The acme example pack ships one graded case and two trigger cases (#186).
