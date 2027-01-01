---
bump: patch
---
- Guards: one command reader for every guard (#511). `read_command` in `guard_common.py` finds the simple commands that would run, past wrappers (now `stdbuf`, `ionice`, `setsid`, `chrt` and `taskset` too), quotes, `$'…'`, line joins, reserved words and variables the command set, and reads what a command hands to a shell (`sh -c`, `eval`, `$(…)`, backticks, `echo … | sh`, a heredoc fed to a shell). `guard_outward.py`, `guard_secrets.py` and `guard_tiers.py` read through it and drop their own splitting.
- Guards: a rule matches a program and its words, not a quoted argument a program takes only as text, so `git commit -m "docs: gh pr create"`, `rg "git push" docs` and `cat > notes.md <<'EOF'` no longer ask (#479). A command the reader can't read, such as an unclosed quote, is a hard stop, `unreadable`.
- Secrets guard: the `cd`, `pushd`, `eval`, wrapper and search cases of #481 and the `git-runs-write` cases of #485 (backticks, `$((1<<X))`, copies into the home folder, `~/.GITCONFIG`, and two false asks), each now a sample or a test.
- Tests: `tests/guard_spellings.py` writes every guard sample and near miss the ways review found to spell it, and `tests/test_guard_spellings.py` fails when a spelling gets another decision or a quoted mention of a sample asks.
