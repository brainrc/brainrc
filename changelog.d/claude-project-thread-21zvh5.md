---
bump: patch
---
- The guard's `brainrc gate approve` and `brainrc guard mode` asks no longer fire on a command
  whose every part only reads or prints text: a commit message, `git log`, `grep` or `echo` that
  quotes those words (#452). Anything else that holds the words still asks, including a pipe into a
  shell, `python3 -c`, `man -P`, `git grep -O` (also bundled, as `-nO`), a `GIT_PAGER` or a
  redirect into a file such as a git hook, and `python -m brainrc.__main__` and
  `-m brainrc.cli` now count as brainrc. Both rules keep their guard samples.
