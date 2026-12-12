---
bump: patch
---
- `evals.py check` grades a folder a run wrote, not only a Gatework run (#170): a case names it
  with `run_dir`, a `pack` check passes when `validate --pack` does with no warnings and the pack
  has the domain rows, tripwires and dated facts the case asks for, and `as_of` grades on a fixed
  day so a recorded run's facts don't go stale. brainrc/packs' `pack-builder` uses it for its
  recorded run (#169, #170).
