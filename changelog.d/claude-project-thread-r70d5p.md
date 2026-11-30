---
bump: patch
---
- The Claude Code plugin now ships from `plugins/brainrc/`: its manifest, a copy of each hook it
  runs, and LICENSE. An install copies about 64 KB instead of the whole repo (8.5 MB), and
  `brainrc plugin` keeps the copies in step with `overrides/claude/hooks/` (#175).
  `.claude-plugin/` now holds only the marketplace; install and update commands are unchanged.
