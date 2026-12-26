---
bump: patch
---
- Core's rules are shorter: always-loaded tokens drop from ~632 to ~442 (30%). The scope rule is
  merged into the smallest-change rule it repeated, and the "search before reading" and shell
  string-variable rules leave core (#304).
