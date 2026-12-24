---
bump: patch
---
- Ruff (lint) and Pyright (basic mode) now check `brainrc/`, `scripts/` and `overrides/` in CI and pre-commit, as development tools only: nothing in brainrc imports them and `pip install brainrc` pulls in nothing new. The current findings are fixed, or silenced on their line with the reason; the Pyright ones left are tracked in #486, and the reformat and the tests come next (#427).
