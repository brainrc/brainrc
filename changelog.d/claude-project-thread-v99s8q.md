---
bump: patch
---
- **[pack contract]** Guard tiers (E34, #407), part 1. The guard hooks log every deny, ask and allow
  to `guard-log.jsonl` in the settings home (the rule's id, the tool, the repo and a few matched
  words, never the whole command or a token), and `brainrc guard stats` counts them (#408).
- Core's rules no longer ask in chat for a step the guard hook asks about or a Gatework gate
  approved, and still ask before messages to people and public posts (#409).
- **[pack contract]** `[[guard.allow]]` in a pack (pack API 1.3) and `guard.local.toml` in the
  settings home (`[guard] mode`, `log` and your own rules) let a command or MCP tool run with no
  prompt. A deny beats an ask beats an allow; `validate` refuses an allow that would match a hard
  stop or names a shell, and the hook never lets one cover a hard stop (#410).
- `git push` and `gh pr create` are parsed: a plain push of your own branch to `origin` (not
  origin's default branch, read from git, or a protected name) and `gh pr create --draft` run with
  no prompt in balanced mode, the default. Force pushes, `--force-with-lease`, `+refspec`,
  `:branch` deletes, tags, pushes to the default branch and non-draft PRs still ask (#411).
