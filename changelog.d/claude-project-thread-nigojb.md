---
bump: patch
---
- The secrets guard asks before an edit tool or Bash command writes a file git runs (`.git/hooks/*`, core.hooksPath, `.git/config`) and before `git config` sets a key that names a program; `git log --output`, `uniq IN OUT` and `tree -o` no longer count as only reading text (#473).
- Guard samples now cover the MCP decisions (write words, pinned annotations, hard words, people and SQL in arguments) and the secrets guard's shell checks, `gate-file-unsure` included; a test fails when one has no risky sample or near miss, and every harness whose guard sees the call runs them (#465).
