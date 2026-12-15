---
bump: patch
---
- The guard's `brainrc gate approve` and `brainrc guard mode` asks fire only when brainrc
  (`brainrc`, `scripts/brainrc.py` or `python -m brainrc`) is the program run. A commit message,
  `grep`, `git log` or another text program that only quotes those words no longer asks in Claude
  Code or gets refused in the other harnesses (#452). Both rules keep their guard samples.
