---
bump: patch
---
- Ruff fails a file opened, read or written without an encoding (`PLW1514`, turned on alone among
  Ruff's preview rules), because Windows reads and writes cp1252 by default and seven PRs needed a
  later fix for it. The 34 calls it found now name UTF-8 (one, a `.cmd` file that cmd.exe reads,
  names the locale's encoding), and AGENTS.md and `docs/enforcement.md` say so (#506).
