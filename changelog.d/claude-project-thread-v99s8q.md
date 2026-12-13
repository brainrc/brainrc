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
  prompt. An allow's words match the command's from the start, one for one; a scoped allow is
  checked where the command runs and never covers `--repo` or `--context` elsewhere; a `tool` allow
  names one MCP server, covers only read tools when it names them by glob, and never covers a tool
  that merges, deletes, publishes, sends, reviews or reaches people, a call that names attendees
  or other people anywhere in its input, an event or booking change that may mail them, a call
  that writes over HTTP, or SQL that isn't a plain read under every dialect (every statement a
  SELECT, SHOW, DESCRIBE, VALUES, EXPLAIN without ANALYZE or WITH, with nothing in it that writes or
  reaches out).
  After `make`, `npm`, `go`, `cargo`, `uv`, `pip` and other target runners an allow covers only
  options that change output or speed, never `npx`, `uvx`, `java`, `tsx` or a word anywhere that
  runs any package (`npm exec`, `pnpm --filter web dlx`, `docker exec`), names what `uv run`,
  `go run`, `poetry run`, `bundle exec`, `docker run` or `bun` runs exactly with no unknown option
  before it, and names the packages an install installs. A deny beats
  an ask beats an allow; `validate` refuses an allow that would match a hard stop, names a program
  by glob or one that runs what it's handed (`ssh`, a shell, an interpreter, `npx`), and the hook
  never lets one cover a hard stop (#410).
- `git push` and `gh pr create` are parsed: a plain push of your own branch to `origin` (not
  origin's default branch, read from git, or a protected name) and `gh pr create --draft` run with
  no prompt in balanced mode, the default. Force pushes, `--force-with-lease`, `+refspec`,
  `:branch` deletes, tags, pushes to the default branch however it's spelled (`feat:heads/main`),
  shortened or unknown push options, refs the shell expands, a bare push that any git config file
  widens (`remote.origin.push`, `mirror`, `push.default = matching`) and non-draft PRs still ask (#411).
