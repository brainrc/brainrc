---
bump: patch
---
- Tests: a replay corpus for the guards (#512). `tests/guard_corpus.json` lists 321 ordinary, made-up commands (git, gh, package managers, builds, search, file edits, heredocs, loops) with the decision the guards give each; `tests/test_guard_corpus.py` and every harness's guard fail when a decision moves, naming each command. A PR that means to change one runs `python3 tests/guard_corpus.py --write` and says why.
- Tests: Codex's shared guard cases read its `allow` (a tier 1 step) as no objection, as the other harnesses' do.
