---
bump: patch
---
- `brainrc pin-mcp` marks each tool the guard will run with no prompt, by the guard's own check (a
  read-only tool named like `delete_records`, or any tool in strict mode, still asks and gets no mark),
  and asks before it adds hints to a pin that has none or a damaged entry, instead of adding them with
  no confirmation (#453).
