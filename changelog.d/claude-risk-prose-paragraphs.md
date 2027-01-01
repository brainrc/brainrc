---
bump: patch
---
- `brainrc risk`: a docs line grades medium when it holds part of a command wrapped across the lines of its paragraph ("Then run uvx" then "brainrc-cli status"), or a command dressed in markup, quotes or a capital (`**uvx** brainrc-cli status`, `'pip install x'`, `Pip install x`) (#491). A list item or a heading starts a paragraph of its own.
- `brainrc risk`: more commands count in prose: `bun install`, `cargo binstall`, `asdf`, `nvm`, `mise`, `fnm` and `volta` installs, an `.exe`, `.msi`, `.pkg`, `.dmg` or `.AppImage` to run, `setup.py`, and a package named like an English word with a version (`npx the@1`).
