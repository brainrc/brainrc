---
bump: patch
---
- **[pack contract]** `brainrc audit-facts` (#154) checks the claims in a pack's dated facts, on
  demand. A pack declares `[[claims]]` extractors in `pack.toml` (a pattern and a read-only check
  command with `{claim}`); the audit runs each check once, never through a shell, and sorts the
  claims into TRUE, FALSE and UNVERIFIED, with `--json` and `--list`. A check the guard would ask
  about, a pack guard rule matches, or one that writes is refused. `validate` checks the
  declarations and never runs one. Pack API 1.2 adds `[[claims]]`; `examples/pack-acme` declares two.
