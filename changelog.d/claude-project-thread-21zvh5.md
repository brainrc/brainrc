---
bump: patch
---
- **[pack contract]** Guard rules prove themselves (E36, #425). A pack's `match` and `tool` rules take
  `samples` and `near_misses` (pack API 1.4): what the rule must match and what it must not.
  `validate` fails when a rule decides one the other way, and a pack that requires `^1.4` must give
  each rule at least one of each (older packs get a warning). Core's own command rules carry samples
  in `tests/guard_samples.py`, and the tests run every sample through each harness's guard, so no
  harness decides one differently.
