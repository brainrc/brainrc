---
bump: patch
---
- `brainrc pin-mcp` marks each tool its annotations make read-only, which the guard runs with no
  prompt, and asks before it adds hints to a pin made before it kept them, instead of adding them
  with no confirmation (#453).
