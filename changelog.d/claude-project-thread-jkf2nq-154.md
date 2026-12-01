---
bump: patch
---
- **[pack contract]** `brainrc audit-facts` (#154) checks the claims in a pack's dated facts, on
  demand. A pack declares `[[claims]]` extractors in `pack.toml` (a pattern and a read-only lookup
  with `{claim}`); the audit runs each check once, from an empty folder and never through a shell,
  and sorts the claims into TRUE, FALSE and UNVERIFIED, with `--json` and `--list`. A check must be
  a lookup on a short list (`gh api` GET, `git ls-remote`, `curl` and `wget --spider` on http(s)
  URLs, `host`, `dig`, `nslookup`, `getent hosts`); shells, interpreters and scripts never run,
  and the guard and pack guard rules hold on top. `validate` checks the declarations, including
  that claim names are unique, and never runs one. Pack API 1.2 adds `[[claims]]`;
  `examples/pack-acme` declares two.
