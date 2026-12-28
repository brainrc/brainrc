---
bump: patch
---
- Opt-in `[sandbox] protect_gate_files` in `guard.local.toml` compiles core gate files into Claude Code's sandbox and records those entries in `settings-owned.json`. Off, apply writes the same settings as before (#451).
- `brainrc sandbox` prints an `srt` config from the same path and host deny rules, including the `network.allowedDomains` list `srt` requires. docs/guardrails.md documents a Docker Sandboxes profile for unattended runs and that the sandbox covers Bash, not Read or WebFetch.
- `tilde()` writes `~` only for paths under the home directory, so a sibling whose name starts with that home stays absolute.
- `brainrc/pstack` is an official pack ID so brainrc/packs can ship the `pstack/` pack.
