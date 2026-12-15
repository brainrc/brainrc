---
bump: patch
---
- The secrets guard reads a relative path such as `.`, `..` or `*/gat*` from the folder the tool
  call runs in (the payload's `cwd`), not from the hook's own folder, in Claude Code and the other
  harnesses alike. Before, `grep -r . .` or `cat */gat*` run from a folder above the settings home
  got no objection when the hook started elsewhere, and from `/` every relative path counted as
  above it (#455).
