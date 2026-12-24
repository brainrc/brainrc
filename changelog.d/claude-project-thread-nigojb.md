---
bump: patch
---
- The secrets guard asks before an edit tool or Bash command writes a file git runs (`.git/hooks/*` and a submodule's, core.hooksPath, `.git/config` and a worktree's or submodule's, `~/.gitconfig`, `~/.config/git/config`; heredocs, any case and globs included) and before `git config` sets a key that names a program (by how the key ends, `alias.*`, `pager.*`, `include.path`, `--edit`; option values and subcommands are read past), and before `git init` or `git clone --template`; `git log --output`, `uniq IN OUT` and `tree -o` no longer count as only reading text (#473).
- Guard samples now cover the MCP decisions (write words, pinned annotations, hard words, people and SQL in arguments) and the secrets guard's shell checks, `gate-file-unsure` included; a test fails when one has no risky sample or near miss, and every harness whose guard sees the call runs them (#465).
