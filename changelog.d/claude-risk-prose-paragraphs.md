---
bump: patch
---
- `brainrc risk`: a docs line grades medium when it holds part of a command wrapped across the lines of its paragraph ("Then run uvx" then "brainrc-cli status"), or a command dressed in markup, quotes, a character reference or a capital (`**uvx** brainrc-cli status`, `p**ip** install x`, `&#112;ip install x`, `'pip install x'`, `Pip install x`) (#491). A capital counts only before a flag, a path or an install-style subcommand, so "Terraform state lives in S3" stays prose. A list item or a heading starts a paragraph of its own, and each paragraph is read once.
- `brainrc risk`: in a changelog fragment or a living spec, inline code that starts with a command the docs check knows (`` `pip install x` ``, `` `gh extension install x` ``, `` `docker pull x` ``) grades medium; `` `brainrc add` `` and run folders in `dev/specs/` stay low.
- `brainrc risk`: more commands count in prose: `bun install`, `cargo binstall`, `asdf`, `nvm`, `mise`, `fnm` and `volta` installs, an `.exe`, `.msi`, `.pkg`, `.dmg` or `.AppImage` to run, `setup.py install` or `run setup.py` (not a mention of `setup.py`), and a package named like an English word with a version (`npx the@1`).
