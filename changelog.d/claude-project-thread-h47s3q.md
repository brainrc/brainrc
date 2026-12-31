---
bump: patch
---
- brainrc reads and writes its text files as UTF-8 everywhere, and Ruff fails a file opened, read or
  written without an encoding (`PLW1514`, turned on alone among Ruff's preview rules), because
  Windows reads and writes cp1252 by default and seven PRs needed a later fix for it. The 34 calls
  Ruff found and 69 more it can't see now name UTF-8 (a `.cmd` file that cmd.exe reads names the
  OEM code page). `tests/test_encoding.py` fails a call without an encoding in `brainrc/`,
  `scripts/` or the hooks even where Ruff can't see it, and AGENTS.md and `docs/enforcement.md` say
  so (#506).
