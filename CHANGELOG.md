# Changelog

The core version lives in [`VERSION`](VERSION). Packs pin it with `requires_core`
([docs/packs.md](docs/packs.md#compatibility)).

Entries tagged **[pack contract]** change what packs can rely on: `pack.toml` keys and
extensions, the rendered `extensions.md`, naming and layout rules. While the version is `0.x`,
a breaking pack-contract change bumps MINOR. After `1.0`, it bumps MAJOR. Everything else
(new skills, fixes, docs) bumps PATCH.

Every PR adds a fragment in [`changelog.d/`](changelog.d/README.md). On merge, the release
workflow folds the fragments in under the next version, bumps `VERSION`, and tags `vX.Y.Z`.
There is no Unreleased section: `main` is what users pull, so `VERSION` always describes it.

## 0.8.80 (2027-01-02)

- `brainrc risk`: a docs line grades medium when it holds part of a command wrapped across the lines of its paragraph ("Then run uvx" then "brainrc-cli status"), or a command dressed in markup, quotes, a character reference or a capital (`**uvx** brainrc-cli status`, `p**ip** install x`, `&#112;ip install x`, `'pip install x'`, `Pip install x`) (#491). A capital counts only before a flag, a path or an install-style subcommand, so "Terraform state lives in S3" stays prose. A list item or a heading starts a paragraph of its own, and each paragraph is read once.
- `brainrc risk`: in a changelog fragment or a living spec, inline code that starts with a command the docs check knows (`` `pip install x` ``, `` `gh extension install x` ``, `` `docker pull x` ``) grades medium; `` `brainrc add` `` and run folders in `dev/specs/` stay low.
- `brainrc risk`: more commands count in prose: `bun install`, `cargo binstall`, `asdf`, `nvm`, `mise`, `fnm` and `volta` installs, an `.exe`, `.msi`, `.pkg`, `.dmg` or `.AppImage` to run, `setup.py install` or `run setup.py` (not a mention of `setup.py`), and a package named like an English word with a version (`npx the@1`).

## 0.8.79 (2026-12-31)

- CI's `lint and types` job checks the workflows with actionlint, and the workflows and actions with
  `zizmor --offline`, both pinned, because three PRs needed review rounds on workflow security and nothing checked it.
  The test job's checkout no longer keeps the token (`persist-credentials: false`). The release
  checkout keeps it, since the push without the deploy key needs it, and `docs.yml` keeps its
  `workflow_run` trigger; both say why in a `# zizmor: ignore[...]`. `check_pr.py` fails a bare
  `# zizmor: ignore`, as it does a bare `# noqa` (#508).

## 0.8.78 (2026-12-31)

- brainrc reads and writes its text files as UTF-8 everywhere, and Ruff fails a file opened, read or
  written without an encoding (`PLW1514`, turned on alone among Ruff's preview rules), because
  Windows reads and writes cp1252 by default and seven PRs needed a later fix for it. The 34 calls
  Ruff found and 69 more it can't see now name UTF-8 (a `.cmd` file that cmd.exe reads names the
  OEM code page). `tests/test_encoding.py` fails a call without an encoding in `brainrc/`,
  `scripts/` or the hooks even where Ruff can't see it, and AGENTS.md and `docs/enforcement.md` say
  so (#506).

## 0.8.77 (2026-12-31)

- `ruff format` now sets the layout of the code and the tests, and Ruff and Pyright check `tests/` too (Pyright from `tests/pyrightconfig.json`, which doesn't count a value that may be None in a test, since the test then fails anyway). Pyright also fails on a `# pyright: ignore` that is no longer needed, and the PR files check reads a skip's call whole, even when the formatter wrapped it over several lines, and counts only a reason passed as the reason argument (#427).

## 0.8.76 (2026-12-30)

- The `risk` workflow runs again: it moves from `pull_request_target`, which GitHub restricts on
  public repos by default and which ended every run in a startup failure, to `pull_request`. It
  still grades with the base commit's `brainrc risk` and never runs the PR's code; a fork's PR is
  graded but not labelled (#419).
- `scripts/risk_pr.py` reads the repo's `allow_auto_merge` setting and, while it is off, gives that
  as the reason every PR waits for a person; the run summary shows it.
- The PR files check fails a PR that edits a workflow, an action or `scripts/risk_pr.py` unless it
  carries `risk:high`. On `pull_request` a PR runs its own copy of every workflow, this check
  included, so it catches a workflow that stops labelling by mistake, not a deliberate change, and
  nothing may trust the label until labelling moves to a run only main's copy controls.

## 0.8.75 (2026-12-26)

- Core evals in CI (#249): the `evals` workflow runs `evals/tasks.toml`, one-word questions on core's guard-rails, on a real model when a PR changes `rules/`, `skills/` or `agents/`, and fails when a case in `evals/ci-baseline.json` regresses. Each case also runs without the rules, as a control, and the summary names cases that pass either way.
- It skips with a notice until the repo sets the `BRAINRC_EVAL_MODEL`, `BRAINRC_EVAL_MAX_USD` and `BRAINRC_EVAL_USD_PER_MTOK` variables and environment `evals` holds the `BRAINRC_EVAL_ANTHROPIC_API_KEY` secret; that environment's required reviewer approves each run, since a PR's own code runs with the key. PRs from forks never run it.
- `scripts/evals.py ci` stops before any call when the run could cost more than the cap, refuses zero or non-finite prices and caps, and calls `.github/scripts/eval_model.py` by absolute path by default. `.github/scripts/` joins the ci-release high-risk class.
- Draft PRs skip the evals, so a run asks for approval once a PR is ready; the job runs Python with `-I`, and docs/evals.md says what to read before approving and the order to set it up in.

## 0.8.74 (2026-12-26)

- Ruff (lint) and Pyright (basic mode) now check `brainrc/`, `scripts/` and `overrides/` in CI and pre-commit, as development tools only: nothing in brainrc imports them and `pip install brainrc` pulls in nothing new. The current findings are fixed, or silenced on their line with the reason; the Pyright ones left are tracked in #486, and the reformat and the tests come next (#427). A CI step runs the guard hooks under Python 3.9 and 3.10, the `python3` they meet on macOS and Ubuntu 22.04, and checks they decide as on 3.12; `check_pr.py` also asks a reason of `# pyright: ignore`.

## 0.8.73 (2026-12-26)

- Sandbox tickets 038 and 039 and eval case `sandbox-036` grade Gatework's `/brainrc-work --next` (gatework #19).
- docs/gatework.md explains `--budget`; sandbox ticket 040 and eval case `sandbox-037` grade a run budget stop (gatework #20).
- docs/post-deliver.md designs the `measure` phase; sandbox ticket 041, its fixtures and eval cases `sandbox-038` to `040` grade met, missed and inconclusive (gatework #18).
- docs/gatework.md says how stacked PRs merge and how a run's last records reach main (gatework #21).
- `brainrc eval --pack DIR` runs a pack's task cases (`evals/tasks.toml`) on a model command with and without the pack, and reports success, token and cost deltas, with `--json` for the pack registry (#302). examples/pack-acme ships two task cases.

## 0.8.72 (2026-12-26)

- Each `docs/enforcement.md` row ends with the hash of its rule, so a reworded rule fails
  `test_enforcement` until its row is checked again; `--hashes` prints them (#459).
- The `check` action (`brainrc/brainrc/.github/actions/check@<tag>`) runs `brainrc check` on a pull
  request and posts what drifted and the pack permissions the PR adds or removes as one comment it
  keeps current; a PR that adds the first lock lists everything it grants, and a clean PR gets none
  (#326).
- A draft proposal, `docs/lockfile-standard.md`: `brainrc.lock` and the permission manifest as an
  open standard for any tool that installs agent configuration (#334).

## 0.8.71 (2026-12-26)

- validate: a Domains row's `skills` counts only when it is a list, so an int, bool or string no longer crashes the lint or is read letter by letter (#462).
- The unused-agent-tools lint reads `[Read, Bash]`, block lists and `Bash(git:*)`, warns on an agent with no `tools`, and doesn't count a noun or a ban as a use: a ban runs from never, don't or must not, behind any markup, to the end of its clause (not into a later "and run the tests" or past a dash, until or always, and never from inside an if or when clause), and everything under a Must not heading and its subheadings. A shell, shell-session or shellscript code block and a Writes section count as a use, other code blocks don't, and "you'll run" acts (#463).
- A tripwire allow pattern is matched against the clause of the hit, not the whole line (#210). An existing tripwire can newly fail where the allowed word sits in another sentence, as in "Don't use X. It was replaced.": put the allowed word in the hit's own clause.
- Item names that differ only in case collide (#211).

## 0.8.70 (2026-12-25)

- `brainrc risk` grades a diff low, medium or high with its reasons, from one table of path classes
  in `brainrc/risk.py`. High: hooks and their shipped copies and adapters, guard rules, what
  installs, applies and updates packs and from where, CI and release (with the templates people
  copy), secrets, the pack schema, and the tests of each. Medium: dependencies,
  shipped templates, other code and any test code a diff adds or changes. Low: docs, examples
  and test data (only known data files, like JSON, YAML or TOML fixtures, stay low under tests). A pack's `[guard]` rules or a
  new credential file make a diff high; a large diff, a release bump above patch, or one that
  changes, takes out, skips or switches off existing tests, changes a test result, or ends the
  test run early, is at least medium. `--json` for CI and Gatework, `--table` to print
  the table (#417).
- `.github/CODEOWNERS` now names the maintainer for the high-risk paths only, one line for each
  pattern in `brainrc risk`'s high classes, and a test keeps the two in step (#418).
- A new `risk` workflow labels each pull request `risk:low`, `risk:medium` or `risk:high` with
  main's `brainrc risk`, on `pull_request_target` so only main's copy runs and no PR code does. It
  turns on squash auto-merge for a low-risk PR from the repo's owner that is ready, targets `main`
  and has no `needs-human` label, once `main` requires the `validate` check from GitHub Actions,
  and turns it off, failing closed, on any other outcome. The merge runs in a separate job whose
  `auto-merge` environment holds the `AUTO_MERGE_TOKEN`; without it the workflow only labels (#419).
- `release.yml` pushes the release commit and tag with a deploy key, `RELEASE_DEPLOY_KEY` in a
  `release` environment only `main` may use, so `main`'s ruleset can let the key bypass it instead
  of GitHub Actions. Without the key it pushes with `GITHUB_TOKEN` as before. A tag for the version
  that isn't on the commit that set `VERSION` stops the release (#419).
  The dist and Homebrew jobs build from the release commit's SHA, not the tag by name.
- `validate` runs the tests through `scripts/check_test_run.py`, which fails unless unittest
  reported the whole run passing, with at least the base commit's test count less the tests the
  diff takes out, so a test file that exits at import or empties the suite can't pass (#419).
- `brainrc risk` keeps docs low only for plain prose and images: a line of any low Markdown file
  with code in any form (a fence, an indented block, inline code), an HTML tag, a URL or a
  command, any edit inside a code block, or a docs file that isn't Markdown, is medium, so a new
  install command in the README gets a person's review.

## 0.8.69 (2026-12-24)

- Core's guard hooks compile each regular expression the first time a call uses it, and load the gate approval code only for a command with a risky step, so a Cursor shell command spends about a quarter less time in the guards (#430).

## 0.8.68 (2026-12-24)

- The secrets guard asks before an edit tool or Bash command writes a file git runs (`.git/hooks/*` and a submodule's, core.hooksPath, `.git/config` and a worktree's or submodule's, `~/.gitconfig`, `~/.config/git/config`; heredocs, any case and globs included) and before `git config` sets a key that names a program (also after git's own `-C`, `-c` or `--git-dir`; each line of a command is checked on its own, with a backslash line break joining two lines as bash does, and a comment hides only its own line) (by how the key ends, `alias.*`, `pager.*`, `include.path`, `--edit`; option values and subcommands are read past), and before `git init` or `git clone --template`; `git log --output`, `uniq IN OUT` and `tree -o` no longer count as only reading text (#473).
- Guard samples now cover the MCP decisions (write words, pinned annotations, hard words, people and SQL in arguments) and the secrets guard's shell checks, `gate-file-unsure` included; a test fails when one has no risky sample or near miss, and every harness whose guard sees the call runs them (#465).

## 0.8.67 (2026-12-24)

- The secrets guard judges a search with no path from the call's folder: `Grep` with no path, `rg x`, `grep -r x`, `fd` and `find -name k` run in the settings home or above it are refused like the same search of `.` (#470).
- It follows `cd`, `pushd` and `popd` from segment to segment, so `cd .. && cd .. && grep -r x .` is judged from the folder it ends in, and `$PWD` reads as the call's folder rather than the hook's (#471).
- Wrappers (`command`, `nice`, `timeout`, `env`, `xargs`) and variables the command sets (`D=../..; cd $D`) are followed, an empty `popd` leaves the folder as it was, and `cd $UNSET` counts as `cd ~` only when the variable is set nowhere; one set to what can't be told (`D=$(...)`) counts as an unknown folder. After a `cd` the guard can't follow, a search with no path or a relative one asks.
- `rg`, `fd` and `ag` in `~` are allowed again: they skip hidden folders, so they only reach a settings home under `~/.config` with `--hidden`, `-u`, `fd -H` or a ripgrep config file, which counts whether the environment, an earlier `export` or the command itself (`RIPGREP_CONFIG_PATH=... rg`, `env RIPGREP_CONFIG_PATH=... rg`) sets it.
- A command substitution, `$(...)` or backticks, is judged as the subshell it is, before the command around it, so `x=$(cd ../..; grep -r k .)` is refused and `D=$(echo .config)` stays one assignment; one that doesn't close is judged as written.
- The secrets guard reads a `#` inside a word (`a#b`) as text, not the start of a comment that hides the rest of the command.

## 0.8.66 (2026-12-16)

- `brainrc pin-mcp` marks each tool the guard will run with no prompt, by the guard's own check (a
  read-only tool named like `delete_records`, or any tool in strict mode, still asks and gets no mark),
  and asks before it adds hints to a pin that has none or a damaged entry, instead of adding them with
  no confirmation (#453).

## 0.8.65 (2026-12-16)

- On a tool not named for a database, `DELETE payroll p` and `DELETE payroll a` (Oracle's DELETE with
  no FROM, and a table alias) now ask instead of passing as English. A DELETE reads as English only by
  a word like the or a outside a name or alias slot, so "Delete old branches" asks there too (#448).
  An alias counts only after DELETE's table or a FROM, JOIN, USING, INTO or UPDATE name, so notes
  such as "Call mom please" still pass.

## 0.8.64 (2026-12-16)

- An MCP call whose text is a commit trailer with one address (`Co-Authored-By: x <address>`,
  `Signed-off-by:`, any `…-by:` line) no longer counts as reaching a person. A mail header line
  (`Bcc: Eve <address>`), an address group, or any value under a key that names people still
  counts (#449).

## 0.8.63 (2026-12-15)

- The guard's hard ask on `brainrc gate approve` and `brainrc guard mode` also covers code that reaches
  brainrc's gate or guard module or its CLI (`from brainrc import gate`, `from brainrc.cli import main`,
  `importlib.import_module('brainrc.' + 'gate')`), a program run from a variable (`$b gate approve`)
  and `xargs brainrc` with its words from the input (#451).
- The secrets guard refuses a command that writes the guard's settings through a glob
  (`sed -i … $BRAINRC_HOME/guard-rules.js*`), as it already did for the gate files (#451). Only a
  glob that can reach the settings folder counts, so `rm -f tests/guard*` still runs.

## 0.8.62 (2026-12-15)

- The guard's `brainrc gate approve` and `brainrc guard mode` asks no longer fire on a command
  whose every part only reads or prints text: a commit message, `git log`, `grep` or `echo` that
  quotes those words (#452). Anything else that holds the words still asks, including a pipe into a
  shell, `python3 -c`, `man -P`, `git grep -O` (also bundled, as `-nO`), a `GIT_PAGER` or a
  redirect into a file such as a git hook, and `python -m brainrc.__main__` and
  `-m brainrc.cli` now count as brainrc. Both rules keep their guard samples.

## 0.8.61 (2026-12-15)

- The secrets guard reads a relative path such as `.`, `..` or `*/gat*` from the folder the tool
  call runs in (the payload's `cwd`), not from the hook's own folder, in Claude Code and the other
  harnesses alike. Before, `grep -r . .` or `cat */gat*` run from a folder above the settings home
  got no objection when the hook started elsewhere, and from `/` every relative path counted as
  above it (#455).

## 0.8.60 (2026-12-15)

- `brainrc status` always prints the guard mode and where it comes from, `balanced (the default)`
  included, as the #450 changelog said it would (#454).

## 0.8.59 (2026-12-15)

- Every harness's adapter runs core's guards in its own process (#430): `guard_bridge` imports each
  guard and calls its `evaluate` instead of starting a Python per guard, so a shell command in Cursor
  starts one interpreter, not three, and takes about half as long (still just over the 50 ms bar
  on GitHub's runners). Decisions are unchanged.
  `docs/hook-latency.md` has the numbers.

## 0.8.58 (2026-12-15)

- **[pack contract]** Guard rules prove themselves (E36, #425). A pack's `match` and `tool` rules take
  `samples` and `near_misses` (pack API 1.4): what the rule must match and what it must not.
  `validate` fails when a rule decides one the other way, and a pack that requires `^1.4` must give
  each rule at least one of each (older packs get a warning). Core's own command rules carry samples
  in `tests/guard_samples.py`, and the tests run every sample through each harness's guard, so no
  harness decides one differently.

## 0.8.57 (2026-12-15)

- `validate` warns about a rule over 400 tokens or a skill over 5,000, a domain skill missing one of
  its four headings (Validate, Conventions, Review checklist, Never without approval), and an agent
  whose `tools` grants a write or shell tool its text never uses. The caps and lists live in
  `brainrc/lints.py` (#426).

## 0.8.56 (2026-12-15)

- Pins Gatework v0.9.4. Gatework 0.9.2 records an approved gate's shell steps with
  `brainrc gate approve`, so the guard asks once for them; 0.9.3 declares `requires_api = "^1"`; 0.9.4
  adds `brainrc-correct`, which turns a correction into a check, a rule line or a skill edit,
  proposed as a draft for approval (#432).
- `docs/gatework.md` says what `brainrc-correct` does, crediting Cursor's pstack (MIT) (#432).

## 0.8.55 (2026-12-15)

- Rules into checks, part 1 (E36): `tests/test_import_boundary.py` fails on any import in `brainrc/`
  or a hook that isn't the standard library, and on a hook importing `brainrc` (#423). A new `PR
  files` job in `validate.yml` runs `scripts/check_pr.py`: a PR may not edit `VERSION`,
  `CHANGELOG.md` or `dist/`, adds exactly one `changelog.d` fragment (none with the `no-changelog`
  label), and gives a reason on the same line for every skip, `noqa`, `type: ignore` or
  `pragma: no cover` it adds (#424, #428). `docs/enforcement.md` names the check behind every rule in
  `rules/` and `AGENTS.md`, or why it stays prose, and a test keeps it complete (#429).

## 0.8.54 (2026-12-15)

- Guard: a step approved with `brainrc gate approve` passes once inside the run's checkout for 24
  hours (HMAC-signed; `gate.key` stays out of tool calls). (#412)
- Guard: pinned MCP annotations decide read-only, destructive and open-world tools. (#413)
- Guard: `guard.mode` strict, balanced and trusted each have their own rules, `brainrc guard mode`
  switches with no apply, `brainrc status` shows the mode, and tool calls can't write the guard's
  settings. (#414)
- Guard: in tools that can't ask (Codex, Copilot, Gemini CLI, Cursor, Devin, Kiro, OpenCode), tier 1
  steps such as a push of your own branch or a draft PR now pass, a tier 2 refusal says how to allow
  it, and hard stops are still refused; docs/guardrails.md has a table per tool. (#415)

## 0.8.53 (2026-12-14)

- Guard: an MCP SQL call is a read only if it reads under every dialect (`#` as a comment or an
  operator, a backslash as an escape or not); a leading `;`, a `#` comment or an invisible
  character no longer hides a write, and every string under a SQL key on a database tool is
  checked. Functions that reach out or run SQL (`net.http_post`, `pg_notify`,
  `run_command_on_workers`, `SYSTEM$...`) aren't reads, quoted or not, and a whole-server allow
  trusts only functions known to read, unqualified or from `pg_catalog`. On other tools, SQL in
  `native`, `text` and `body` is checked too, and once a string starts with a statement word and
  doesn't read as English under every dialect reading (English words in comments, strings
  or names don't count), only a plain read passes. A comment between a quoted name and its
  bracket no longer hides a call. (#441, #442, #443)
- Guard: interpreters match by family with any build before or after the name (`python3.13t`, `py3`,
  `ipython`, `node-22`, `php-cgi`), program names drop their folder, version and Windows suffix
  (`npm.cmd`, `pip3.12`), more runners count (`irb`, `ghci`, `wsl`, `ansible`, `tmux`), `exec`,
  `ssh`, `shell`, `attach` and the like open a shell where a subcommand goes (not in `grep exec` or
  `make shell`), a package manager's subcommand that installs or updates packages is an install,
  after an option too, a fetch call with a body under a key named for one, a method override or
  a GraphQL mutation in any field writes, and a call that names users, channels, chats, threads
  or owners, or has a field that is only addresses or numbers (`Bob <bob@acme.example>`, `tel:`),
  reaches people; an address inside free text no longer does. (#444, #445)

## 0.8.52 (2026-12-13)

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
  with an HTTP method that writes, or SQL that isn't a plain read (every statement a SELECT, SHOW,
  DESCRIBE, VALUES, EXPLAIN without ANALYZE or WITH, with nothing in it that writes).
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

## 0.8.51 (2026-12-12)

- `evals.py check` grades a folder a run wrote, not only a Gatework run (#170): a case names it
  with `run_dir`, a `pack` check passes when `validate --pack` does with no warnings and the pack
  has the domain rows, tripwires and dated facts the case asks for, and `as_of` grades on a fixed
  day so a recorded run's facts don't go stale. brainrc/packs' `pack-builder` uses it for its
  recorded run (#169, #170).

## 0.8.50 (2026-12-02)

- `brainrc/pack-builder` is an official pack ID (#168): the pack-builder skill, which reads your
  instruction files, interviews you and writes a pack plan to approve, ships as a folder of
  brainrc/packs. It is not a default pack, so nothing changes until you enable it.

## 0.8.49 (2026-12-01)

- **[pack contract]** `brainrc audit-facts` (#154) checks the claims in a pack's dated facts, on
  demand. A pack declares `[[claims]]` extractors in `pack.toml` (a pattern and a read-only lookup
  with `{claim}`); the audit runs each check once, from an empty folder and never through a shell,
  and sorts the claims into TRUE, FALSE and UNVERIFIED, with `--json` and `--list`. A check must be
  a lookup on a short list (`gh api` GET, `git ls-remote`, `curl` and `wget --spider` on http(s)
  URLs, `host`, `dig`, `nslookup`, `getent hosts`); shells, interpreters and scripts never run,
  and the guard and pack guard rules hold on top. `validate` checks the declarations, including
  that claim names are unique, and never runs one. Pack API 1.2 adds `[[claims]]`;
  `examples/pack-acme` declares two.

## 0.8.48 (2026-12-01)

- **[pack contract]** Facts, built in (#153): a pack's facts skill keeps a thin `SKILL.md` and one
  reference per topic, each with `verified: YYYY-MM-DD` and `owner:` frontmatter. `validate` warns,
  never fails, when a dated fact is older than the pack's new `max_fact_age_days` (default 90); a
  `verified` that isn't a date fails. Pack API 1.1 adds both, so `^1` pins keep working.
  `brainrc new pack` writes the dated layout, and `examples/pack-acme` has an `acme-facts` skill.

## 0.8.47 (2026-11-30)

- Pack tiers and signatures: each pack index entry has a `tier` (`official`, `verified` or
  `community`). `brainrc add` checks an official or verified pack's keyless Sigstore signature with
  `cosign verify-blob`, against the signing workflow at the release tag and GitHub Actions' OIDC
  issuer; without cosign or a bundle it refuses unless you pass `--no-verify`, and a check that
  fails always stops it. An entry whose tier doesn't fit the pack can't be added, and `add` refuses
  a pack whose `pack.toml` claims an official id the index doesn't list as official. Community
  packs get a warning,
  and `search` shows each pack's tier. The signed statement and identities are in
  `docs/packs/pack-index.md#tiers-and-signatures` (#319).

## 0.8.46 (2026-11-30)

- `brainrc search` and `brainrc add <pack>` read `packs.json` from the pack index (brainrc/index by
  default; `--index` or `BRAINRC_INDEX` names a git URL, folder or file). `add` fetches the pack's
  release tag into a staging clone, checks the commit the index records, `subdir` and
  `requires_api`, validates the pack without running its tests, shows the commits and files that
  change when it is already installed, then writes `packs.local.toml` and applies, which records
  the commit in `brainrc.lock`; an apply that stops before writing puts both back. Schema in
  `docs/schemas/packs.json.schema.json`, guide in `docs/packs/pack-index.md` (#187).

## 0.8.45 (2026-11-30)

- Packs ship evals: `scripts/evals.py check <project> <pack | cases folder | case>` grades every
  case in a pack's `evals/cases/` (or a folder) that has a run, skipping the rest, and
  `evals.py triggers --pack <dir>` scores a pack's `evals/triggers.toml` with its skills in the
  prompt, enabled or not. The acme example pack ships one graded case and two trigger cases (#186).

## 0.8.44 (2026-11-30)

- The Claude Code plugin now ships from `plugins/brainrc/`: its manifest, a copy of each hook it
  runs, and LICENSE. An install copies about 64 KB instead of the whole repo (8.5 MB), and
  `brainrc plugin` keeps the copies in step with `overrides/claude/hooks/` (#175).
  `.claude-plugin/` now holds only the marketplace; install and update commands are unchanged.

## 0.8.43 (2026-11-30)

- Install-time check: macOS runs every install route in one job instead of four, so a weekly run
  no longer fails when GitHub has too few macOS runners (on Nov 16 and 23 the macOS jobs waited
  15 minutes for a runner and were cancelled before they started). Linux keeps one job per route.

## 0.8.42 (2026-11-30)

- Reword a line in the campaign-117 spec log that the local tripwire check flagged on `main`.

## 0.8.41 (2026-11-28)

- This repo's own Gatework records (run folders, living specs, campaigns) moved from `specs/` at
  the root to `dev/specs/`, and AGENTS.md names it as the repo's specs directory, so new runs write
  there too (#175). Gatework still writes `specs/<slug>/` in your project.

## 0.8.40 (2026-11-28)

- **[pack contract]** Packs pin the pack API now, a version of its own (`PACK_API`, 1.0, in
  `brainrc/packapi.py`), with `requires_api = "^1"`. Core releases that change only content leave
  it alone, so the pin survives them. Constraints take `^` too. `new pack`, the pack template and
  the example packs write `requires_api` (#174).
- **[pack contract]** `requires_core` is deprecated. It still works: alone, it is checked against
  core's version as before, and `validate --pack` warns; beside `requires_api` it is ignored, left
  for older cores. It goes no sooner than pack API 2.
- docs/packs.md#compatibility writes down what pack API 1 freezes and the policy: MINOR adds,
  MAJOR removes or changes, and a deprecation warns for at least one core minor release first.
  docs/schemas/pack-api/1.0.json is the frozen list, and a test fails when the contract changes
  without `PACK_API` moving (`scripts/pack_api.py --write` freezes a new version).

## 0.8.39 (2026-11-28)

- The roadmap lists E16 (native Windows) as shipped in Gate B now that epic #120 is closed, and its
  campaign record marks #179 delivered.

## 0.8.38 (2026-11-28)

- Windows without symlinks works end to end (#179, #120). Where git checks a pack out with
  `core.symlinks` off, each of the pack's links arrives as a plain file holding its target; copy mode
  now copies what that file points to (a chain of them too, or an item that is one), and validate
  reads a Markdown link through it. Gatework is pinned to v0.9.1, which accepts its `roles/`
  stand-in where brainrc copies it.
- `link_mode = "auto"` on Windows now also copies where git doesn't make links (`core.symlinks` off,
  Git for Windows' default), even with Developer Mode on. macOS and Linux are unchanged.
- The Windows CI cells now block, and every cell applies, checks and uninstalls in copy mode with
  symlinks off (`scripts/check_apply.py --copy`). `docs/install.md` lists Windows as supported.

## 0.8.37 (2026-11-28)

- Native Windows hooks (#178): on Windows, `apply` writes each of brainrc's hooks as one Python call
  (`py -3 -X utf8 -I -c "..."`, falling back to `python`) instead of a POSIX shell line, in the field
  each tool's docs give for it: Claude Code's exec form, Codex's `commandWindows`, Copilot's
  `powershell`, and `command` for the rest. `doctor` checks the Windows line, and OpenCode's plugin
  runs its guards with `py -3` or `python` on Windows. macOS and Linux output is unchanged.

## 0.8.36 (2026-11-27)

- Copy mode (#177, epic #120): where a symlink can't be made (Windows without Developer Mode or
  admin rights), `apply` copies each skill, agent, command, hooks dir and instructions file and
  records the copy in `copies.json`. `link_mode` in `brainrc.local.toml` (`auto`, `symlink`,
  `copy`) or `BRAINRC_LINK_MODE` sets it. `status` and `doctor` show a copy whose source changed as
  `UPDATE` and one edited by hand as `EDITED`, which `apply` never overwrites and `uninstall`
  keeps as a backup. macOS and Linux still link, byte for byte as before.

## 0.8.35 (2026-11-26)

- Each AI tool now has an adapter in `brainrc/adapters/`, one module per tool, behind a small
  Python interface: its agent and settings formats, how it spells an MCP server, the guard rules
  its sandbox takes, and its name. `harnesses.toml` stays the paths file, `harnesses.local.toml`
  overrides included, and `apply` writes the same files for Claude Code, Codex, OpenCode,
  Antigravity, Cursor and Gemini CLI as before (golden tests hold every one). A Python package can
  add a tool with no change to core, through one entry point in the `brainrc.adapters` group
  ([tool adapters](docs/adapters.md)) (#306).
- `apply` now manages GitHub Copilot: the Copilot CLI and VS Code's Copilot agent share
  `~/.copilot` (`COPILOT_HOME`), which gets your skills, `copilot-instructions.md`, MCP servers and
  a `preToolUse` guard in its own hook file, `hooks/brainrc.json` (#307).
- Gemini CLI gets a `BeforeTool` guard and MCP servers in `~/.gemini/settings.json`. Google ended
  it for individual accounts in June 2026 (it goes on for Code Assist and paid API keys), so it
  stays off by default: `[gemini] enabled = true` in `harnesses.local.toml` turns it on (#308).
- `apply` now manages Devin Local, the agent in Devin Desktop, which Windsurf became:
  `~/.config/devin` gets your skills, `AGENTS.md`, MCP servers and a `PreToolUse` guard in
  `config.json` (#309).
- `apply` now manages Kiro (`~/.kiro`, `KIRO_HOME`): skills, an `AGENTS.md` in global steering,
  MCP servers and a `PreToolUse` guard in its own hook file, `hooks/brainrc.json` (#310).
- `apply` now manages Amp (`~/.config/amp`): skills, `AGENTS.md` and MCP servers under
  `amp.mcpServers`. Amp has no command hooks, so it gets no guard (#311).
- `apply` now manages JetBrains Junie (`~/.junie`): skills, subagents, `AGENTS.md`, MCP servers and
  a `PreToolUse` guard in `config.json` that can ask as well as deny (#312).
- Each new tool is managed only once its folder exists, and its guard is tested with payloads
  shaped like its docs, not yet in the live tool ([guardrails](docs/guardrails.md)).
- Uninstall takes both brainrc's hooks and its MCP servers out of a file that holds both, as Gemini
  CLI's `settings.json` does, and an installed adapter's own agent format is cleaned up like
  OpenCode's. A tool that is off no longer reports a conflict for a settings or MCP file brainrc
  can't parse when nothing of brainrc's is in it, such as a Gemini CLI `settings.json` with
  comments.

## 0.8.34 (2026-11-26)

- CI now runs local tripwires on every pull request and push to `main`, with the terms from the
  `TRIPWIRE_TERMS` repository secret, so changes made in cloud sessions or on github.com can't skip
  the check. The log names a match's file, line and term number, never the term. Without the secret
  the check skips with a notice, and fork PRs are checked on the merge to `main` (#344).
- `validate --local-tripwires FILE` reads the terms from FILE instead of `tripwires.local.toml`.

## 0.8.33 (2026-11-26)

- Gatework's pin moves to v0.9.0. Gatework 0.9 no longer ships `brainrc-go-service`,
  `brainrc-db-migrations`, `brainrc-terraform`, `brainrc-aws`, `brainrc-kubernetes`,
  `brainrc-gitops` or `brainrc-containers`: enable the official `brainrc/go`,
  `brainrc/terraform-aws` and `brainrc/kubernetes` packs from brainrc/packs to keep them
  (docs/upgrade.md). The `app` starter no longer excludes them, and switching starters clears the
  old exclude lines.
- The docs pin brainrc/packs at its first tag, `v0.1.0`, instead of `v1.0.0`.

## 0.8.32 (2026-11-26)

- A git pack can come from one folder of a repo: `subdir = "python"` next to `git` and `ref`, so one
  repo (brainrc/packs) holds many packs. The lock records the folder (lock version 3 when one is
  set), and `install --frozen` and `check` honour it (#121).
- An item `exclude` leaves out no longer collides, so an official pack can take over a skill a
  default pack still ships while that pack's copy is excluded (#318).
- `brainrc/python`, `brainrc/node-ts` and `brainrc/rust` are official pack IDs, and the official
  table in docs/packs.md links each pack's folder in brainrc/packs (#183, #184, #185).
- Docs say where the official packs live (folders of brainrc/packs, enabled with `subdir`): the
  README, Gatework's domain skills and how to share one, the tutorial and stack-pack guide, the
  glossary, upgrading a pack, and the new `subdir` errors in troubleshooting.

## 0.8.31 (2026-11-26)

- Cursor, OpenCode, Codex and Antigravity enforce packs' `[[guard.deny]]` and `[[guard.ask]]` rules
  under each pack's `[scope]`, judged where the command runs, by running core's Claude Code guards.
  A pack's deny wins over any ask. Where a tool can't ask (Cursor's shell hook, OpenCode, Codex),
  a pack's ask blocks the call and tells the model to ask you to run it (#155, #156).
- Codex gets core's guards through its PreToolUse hooks in `$CODEX_HOME/hooks.json`, for shell
  commands, `apply_patch` (checked for secrets as a write) and MCP calls. Codex asks you to trust
  new hooks once in `/hooks`, and skips them silently until you do. A pack's MCP `tool` rule
  matches Codex's names for the server's tools, which turn `-` into `_` (#157).
- Antigravity gets core's guards on `run_command` through its hooks in
  `~/.gemini/config/hooks.json`, under the name `brainrc`. A pack's ask is a prompt there.
  `harnesses.toml` takes `settings_format = "antigravity"` for that file's shape (#158).
- **[pack contract]** A `[[guard.deny]]` can set `path` or `host` in place of `match` or `tool`.
  `apply` compiles them into Claude Code's sandbox settings (`sandbox.filesystem.denyRead` and
  `denyWrite`, `sandbox.network.deniedDomains`), which the OS enforces on every Bash command, and
  owns the entries it adds as it does permissions. These rules are deny-only and apply everywhere,
  so a scoped pack gives each `scope = {}` (#322).
- OpenCode's guard plugin now checks MCP tool calls too, which it used to let through: it finds
  the server from the ones OpenCode reports as connected and runs the outward guard and packs'
  `tool` rules on them (#156).

## 0.8.30 (2026-11-26)

- **[pack contract]** `[scope]` in `pack.toml` says where a pack applies: globs for a git remote,
  the directory, the kube context, the AWS profile or a ticket ref, any one of which is enough.
  `brainrc scope` lists which enabled packs apply where you are and why, and `brainrc scope
  --extensions` prints the extensions a run there should read, so a work pack's deliver checks stay
  out of a personal repo. `extensions.md` ends with where each scoped pack applies. A pack without
  `[scope]` applies everywhere, as before (#140).
- **[pack contract]** `[[guard.deny]]` and `[[guard.ask]]` in `pack.toml` add rules to core's
  Claude Code guard without a hook of their own: `match` a command (its program, then words in
  order, each a glob) or `tool` an MCP tool glob, with a `reason` and an optional `scope` in place
  of the pack's. `apply` renders them into `$BRAINRC_HOME/guard-rules.json` and `guard_outward.py`
  checks them inside `sh -c`, `eval`, `$(…)` and backticks too; a pack's deny wins over any ask.
  The acme example denies `acme-deploy prod` only inside acme repos. The other tools' guards read
  the file in E11 (#141).
- **[pack contract]** A pack owns the `permissions.allow`, `deny` and `ask` entries its settings
  fragment adds, like its hooks: `apply` records them in `$BRAINRC_HOME/settings-owned.json`, and
  disabling the pack removes exactly those, keeping an entry you had first or another pack still
  lists; `uninstall` removes them too. Before, a fragment's `permissions` was written only into a
  settings file that had none, and never removed (#142).
- `extensions.md` lists, under Pack roles, every agent the other enabled packs install, with its
  file, so the one-session fallback on Codex, Antigravity and Cursor can run a pack's reviewer as a
  role. A pack's agent adds to Gatework's roles and never replaces one. The acme example gains
  `acme-reviewer`. Gatework's dispatch of pack reviewers lands in brainrc/gatework (#143).
- `brainrc.local.toml` takes `[extensions.<namespace>]`: this machine's settings for the pack that
  owns the namespace, checked by that pack on `apply` and `doctor` and listed in `extensions.md`
  after every pack's, so a machine can set Gatework's run mode once Gatework reads it (#144).

## 0.8.29 (2026-11-19)

- `brainrc new skill <name>` writes a skill into the pack you are in (or the one `--pack` names),
  with the prefix and frontmatter filled in, and checks the pack. `--domain GLOB,...` writes a
  domain skill with its four sections and adds a Domains row for those files to `pack.toml`,
  keeping the rest of the file as written. The tutorial's domain skill step now uses it (#159).
- `brainrc new agent <name>` writes an agent with read-only tools (`Read, Grep, Glob`),
  `model: inherit` and a Handoff section in Gatework's handoff format. `--tools` and `--model` are
  checked before anything is written (#160).
- `brainrc new rule <name>` writes `rules/NN-<name>.md` after the pack's last rule, with core's
  rule frontmatter, and prints what it adds to every session against the pack's
  `max_always_tokens` budget (#161).
- `brainrc new command <name>` writes a command with `$ARGUMENTS`. When this machine manages
  Codex, which skips such commands, it says so, and `--as-skill` (offered in a terminal) writes the
  user-invoked skill form instead (#162).
- `brainrc import` reads Windsurf rules: `.windsurfrules`, `global_rules.md` and
  `.windsurf/rules/`. `always_on` rules become rules; `glob`, `model_decision` and `manual` rules
  become skills, a glob rule with a Domains row (#166).
- `brainrc import` turns a Claude Code plugin into a pack: its skills with every file in them,
  agents and commands get the pack's prefix (and references to their old names are rewritten),
  its hooks become a Claude settings fragment with their scripts, and `.mcp.json` becomes
  `mcp/servers.toml` with variable names only. What it can't move is named in a warning (#167).

## 0.8.28 (2026-11-18)

- `brainrc new pack <name>` starts a pack that validates on its first run: `pack.toml` pinned to
  this core's minor series, a README, an `AGENTS.md` for whoever edits it (with `CLAUDE.md` and
  `GEMINI.md` pointing at it for those tools), a first rule, a facts skill, a tripwire, pack tests,
  a CI workflow and a pre-commit config pinned to this core's tag, and a `.gitignore`. In a terminal
  it asks for the name, prefix, harnesses and ticket system; a ticket system becomes an
  `[extensions.gatework.ticket]` table. It is written by the same writer as `brainrc import`, and
  the tutorial's first three pack steps are now this one command (#150).
- `brainrc import` and `brainrc new pack` check every naming rule (reserved, vendor and look-alike
  names too) before they write a pack, not only in the `validate` that follows.
- The pack docs are split by what you came for: the tutorial, how-to guides (use, import, validate
  in CI, and start an employer, team, personal or stack pack, or one from a Claude Code plugin),
  the reference in `docs/packs.md`, whose key tables are generated from the JSON Schemas, and an
  explanation of why packs exist and what you trust when you turn one on. Each page states its
  type, and a test keeps the tables, the types and the nav in step (#152).
- `examples/pack-template` is `new pack`'s output for a pack called `mypack`, with steps for
  renaming it: the contents for a GitHub template repository. `scripts/pack_template.py` keeps it
  in step with `new pack`, and CI validates it with the validate-pack action (#151).
- `brainrc import` and `brainrc new pack` write into a folder that holds only `.git`, such as a
  fresh clone, and `--force` keeps the folder's `.git`. A naming error names the value it refuses.

## 0.8.27 (2026-11-18)

- The default pack is now Gatework v0.8.0, which no longer installs the old spec-agent names
  (`spec-agent`, `kubernetes`, `analyst` and the rest). The next `apply` removes their links; use
  the `brainrc-` names. A pack that still names an old one in `[extensions.gatework]` gets a warning
  until Gatework 0.9.0.

## 0.8.26 (2026-11-18)

- `status` (and `apply`) now list rendered files that are out of date, such as `instructions.md`
  after you edit a rule: `UPDATE` when it differs from what `apply` would write, `CREATE` when
  it's missing, and `PRUNE` for an `extensions.md` or OpenCode agent copy that `apply` deletes.
  Before, `status` said "Everything in sync." until `apply`, and only `doctor` noticed an edited
  rule. `status` and `doctor` now use the same check.

## 0.8.25 (2026-11-17)

- Docs rewritten to be easier to follow and to match brainrc as it is now. The README and install page lead with the one-line install; new pages cover getting started, configuration, every command (checked against the CLI by a test), plugins, MCP servers and upgrading. The site nav is regrouped into Get started, Guides, Gatework and Reference.
- spec-agent is now called Gatework throughout the docs. `docs/gatework.md` replaces `docs/spec-agent.md`, which stays as a pointer, and the old names are listed once in `docs/upgrade.md`.

## 0.8.24 (2026-11-17)

- CI: the Windows `validate` jobs get 15 minutes instead of 10. Their tests take about 8 minutes,
  so a slow runner was hitting the limit and cancelling the job; other platforms keep 10.

## 0.8.23 (2026-11-17)

- Docs site publishing is safer and more exact (#197): the build runs with no write token and a
  separate job pushes `gh-pages`, every build tool is pinned with hashes in
  `.github/docs-requirements.txt`, each release publishes the tag it made, `latest` moves only for
  the newest tag, and links that leave `docs/` point at that tag on GitHub (not inside code).

## 0.8.22 (2026-11-17)

- `scripts/hook_latency.py` measures the median and p95 wall time core's hooks add to each tool
  call (Claude Code and Cursor) and to session start, and the `hook-latency` workflow runs it on
  Linux and macOS. `docs/hook-latency.md` records the numbers against the 50 ms p95 bar: under on
  Linux, over on macOS runners, so the outcome is to port only the guard evaluator to Go (#299).

## 0.8.21 (2026-11-17)

- The README opens with one sentence on what brainrc is and names Gatework as the home of
  spec-agent, and the new `docs/concepts.md` explains harness, item, pack, profile, lockfile and
  scope in plain words (#296).

## 0.8.20 (2026-11-17)

- New `docs/capabilities.md`: one row per tool with where its skills, rules, agents, commands,
  guard hooks and MCP servers land, and what a repo gets. The table is generated from
  `harnesses.toml` (`brainrc capabilities --write`), and `tests/test_capabilities.py` fails when
  the two disagree (#298).

## 0.8.19 (2026-11-17)

- `docs/roadmap.md` groups open epics by release gate (A, B, C) to match the GitHub milestones,
  names E26 to E33, and `test_roadmap.py` checks the gate order and those epics (#300).

## 0.8.18 (2026-11-16)

- A docs site built from `docs/` with MkDocs Material (`mkdocs.yml`), with search, a JSON Schemas
  page and one version per minor release. The new `docs` workflow builds it with `--strict` on
  pull requests and, after each release, publishes the release's tag to the `gh-pages` branch
  for GitHub Pages at the default URL (#197).

## 0.8.17 (2026-11-16)

- A pack's CI can check it in one step: `uses: brainrc/brainrc/.github/actions/validate-pack@<core
  tag>` runs `validate --pack` against the core at that tag and the default packs that core pins
  (`default-packs: "false"` skips them). `.pre-commit-hooks.yaml` adds the `brainrc-validate-pack`
  hook, which does the same with the `brainrc` installed at the `rev` you pin. Both use the new
  `validate --pack <dir> --fetch-defaults`, which fetches the default packs at the refs core's
  `packs.toml` pins into clones of their own, never the ones `apply` links. Core's CI checks both
  example packs with the action, and the install smoke test runs a pack's tests from the
  installed package (#139).

## 0.8.16 (2026-11-16)

- Packs can ship their own tests: `test = "tests"` in `pack.toml` names a directory or `.py` file of
  unittest tests, and `validate --pack` runs them in a fresh Python, failing when one fails or none
  is found (`doctor` and `apply` never run them). `brainrc.testing` runs a guard hook as Claude Code
  does, with `assert_denies`, `assert_asks`, `assert_allows` and `assert_no_opinion`, so hook tests
  need no scaffolding of their own; core's hook tests use it too. The homelab example's guard tests
  now live in the pack and run this way, and CI validates both example packs (#138).

## 0.8.15 (2026-11-16)

- **[pack contract]** `validate` checks more of a pack: relative links in its `README.md` and
  `docs/**` (a `/docs/x.md` link is read from the pack's root, as GitHub does), references inside
  rules (core's too; a relative link in a rule warns, since rules are rendered elsewhere), and
  skills named in prose ("the acme-deploy skill") as well as "`acme-deploy` skill". Only
  `validate` reports these; `apply` still installs the pack. A pack may ship its own OpenCode
  plugin as `overrides/opencode/plugin.js`: `apply` links it beside core's guard plugin
  (`brainrc-guard-<pack>.js`), removes the link with the pack (its entry deleted, too), and the
  lock records it with the pack's hooks. The example packs' READMEs link core's docs on GitHub,
  so a copy keeps working links (#137).

## 0.8.14 (2026-11-16)

- **[pack contract]** Connector config schema: a connector skill declares the keys and types its
  table takes in SKILL.md frontmatter (`metadata.brainrc-config`), and `validate` checks every pack
  table that names it as `connector`: a wrong type or a missing required key fails, an undeclared
  key warns. Only `validate` reports these; `apply` still installs the pack. `instructions` is a
  defined field every connector table may set, in place of free-form `notes`, and the pack's
  tripwires check it (#136).

## 0.8.13 (2026-11-16)

- **[pack contract]** JSON Schemas for `pack.toml`, `mcp/servers.toml` and `harnesses.toml` in
  `docs/schemas/`, with `.taplo.toml` and a `#:schema` first line (written by `brainrc import`) for
  editor completion. `validate` checks a pack's `pack.toml` against its schema: a known key of the
  wrong type fails, and an unknown key warns with the closest known one (`max_always_token`).
  `apply` still installs such a pack, as before (#135).

## 0.8.12 (2026-11-16)

- Install-time check: a Homebrew route over its 90-second limit is now a warning (a `WARN` line, a
  GitHub Actions `::warning::` annotation) instead of a failure, so a slow runner no longer turns
  `main` red. It still fails over a 180-second ceiling, or when the install or the first `status`
  breaks; the other routes still fail over 60 seconds, and an explicit `--limit` is a hard limit
  for every route. Under GitHub Actions each route's result also goes to the job's step summary.

## 0.8.11 (2026-11-16)

- `brainrc init`, run from a project folder, finds its CLAUDE.md, AGENTS.md, Cursor rules and Copilot instructions and offers to import them into a pack (`--import` without asking), asks for a starter profile (`--starter minimal|app|infra`: rules only; recommended without Gatework's infrastructure skills; full), and shows the file, hook and token counts before it writes anything (#297).

## 0.8.10 (2026-11-16)

- `brainrc import` reads GitHub Copilot instructions: `.github/copilot-instructions.md` becomes rules, one per section, in order, and path-specific `.github/instructions/**/*.instructions.md` files become rules (`applyTo: "**"`) or skills: with a Domains row for their globs, or loaded on request when they have only a description or neither. A file for code review only (`excludeAgent: coding-agent`) is skipped. Each keeps a comment naming its file and lines (#165).

## 0.8.9 (2026-11-16)

- `brainrc import` reads Cursor rules (`.cursor/rules/**/*.mdc` and `.cursorrules`): `alwaysApply` rules become rules in order; a rule scoped by `globs` becomes a skill with a row in Gatework's Domains table for those globs; one with only a description becomes a skill. Each keeps a comment naming its file and lines (#164).

## 0.8.8 (2026-11-16)

- `brainrc import` turns a CLAUDE.md or AGENTS.md into a pack: one rule per section, in order, each with a comment naming the file and lines it came from. Claude Code's whole-line `@path` imports are inlined in place, a brainrc project block is left out, and the pack is checked as `validate --pack` would. It goes to `$BRAINRC_HOME/imported/<name>` (or `--to`), and `--enable` adds it to `packs.local.toml` (#163).
- New `brainrc/scaffold.py`: the one writer of a pack's layout (pack.toml, rules, skills), all or nothing, for the importers now and `new pack` (#150) later.

## 0.8.7 (2026-11-15)

- Install-time check (#279): workflow `install-time` runs each install route (`uvx`, `pipx`, `npx`, `brew`) from scratch on ubuntu and macOS and fails one that takes over 60 seconds (90 for Homebrew, which installs Python and builds a virtualenv) from the install command to the first `brainrc status`. `scripts/check_install_time.py` runs each route in a fresh temp HOME with empty caches. Pull requests time this checkout's build (wheel, sdist, packed repo, a formula for the local sdist in a scratch tap); the weekly run, and a manual run, time what's published, and a route whose source doesn't exist yet (no PyPI release, private repo, no tap, no Homebrew) prints SKIP, never PASS; a pip that can't reach PyPI is a FAIL, not a SKIP. Homebrew keeps its own download cache, skips when brainrc is already installed with it, and uninstalls what the check installed. The workflow runs on pull requests and pushes that touch packaging. It isn't a required check.

## 0.8.6 (2026-11-15)

- npx (#278): `npx github:brainrc/brainrc status` runs brainrc from Node through `uvx`, pinned to the repo's `VERSION`, so it needs uv but no Python; without uv the shim says how to get it and exits 127. A root `package.json` (generated by `brainrc plugin` with the other manifests, `private`, no dependencies or scripts) points `bin` at `bin/brainrc.js`; the release commits it with the new version, and `validate` fails when it is stale or the shim is missing. The docs warn that `npx brainrc` without `github:` would run an unrelated npm package. Nothing is published to npm. CI packs the repo and runs the shim against a wheel of the checkout.

## 0.8.5 (2026-11-15)

- Homebrew (#277): `brew install brainrc/tap/brainrc` installs a release from the `brainrc/homebrew-tap` tap. After PyPI publishing, `release.yml` writes `Formula/brainrc.rb` with `scripts/homebrew_formula.py` (the URL PyPI lists for the sdist, checked against the sha256 of the file the run built; no resources, since brainrc is stdlib-only, and a caveat to run `brainrc apply --repair` after `brew upgrade`), installs and tests it with Homebrew, and pushes it to the tap over HTTPS with the fine-grained token in secret `HOMEBREW_TAP_TOKEN` (Contents read and write on the tap only), passed to git by a credential helper so it never lands in a URL or the clone's config. Without the secret the step skips with a notice and the release still succeeds.

## 0.8.4 (2026-11-15)

- The README quickstart installs from PyPI (#276): `uvx brainrc status` to preview, then `uv tool install brainrc` (or `pipx install brainrc`), `brainrc apply` and `brainrc status`. No clone or Python of your own needed; uv fetches one. docs/install.md leads with the PyPI routes and keeps the git URL for releases before PyPI publishing. `check_tutorial.py --readme` runs the quickstart from the temp HOME with `~/.local/bin` on PATH and no other `brainrc` there, drops uv and pip index settings, and `--find-links DIR` makes uv and pip install brainrc offline from a wheel in DIR, which CI builds from the checkout.

## 0.8.3 (2026-11-15)

- Each release now publishes brainrc to PyPI (#108): `release.yml` builds the sdist and wheel from the tag, checks them with `scripts/check_dist.py`, attaches them to the GitHub Release, and uploads them by trusted publishing (OIDC) from a job in GitHub environment `pypi`, with no token. The sdist carries only what the wheel is built from, not `specs/`, `tests/` or `evals/`, and CI builds and checks both files on every PR.

## 0.8.2 (2026-11-14)

- `brainrc audit` lists, per harness, every skill, agent, command, rule, hook and MCP server
  brainrc puts there, with the pack it came from, the pack's commit, the item's sha256 and
  whether it's installed now, then each pack's permissions from brainrc.lock and the MCP tool
  pins. `--json` prints the same as JSON. It makes no network calls, writes nothing, and writes
  home paths with ~ (#291).

## 0.8.1 (2026-11-14)

- `brainrc pin-mcp` approves the tools of the stdio MCP servers brainrc installs for Claude Code:
  it lists them, shows what changed, and on your yes records a hash of each tool definition in
  `$BRAINRC_HOME/mcp-pins.json`. A new SessionStart hook, `check_mcp_pins.py`, warns in the
  session and to the model when a pinned tool is changed, added or removed. It fails open within
  a 4-second budget and records each run's duration in `mcp-pins.last.json`. `apply` names the
  stdio servers whose tools aren't pinned (#290).
- The example packs, the tutorial and the pack docs pin `requires_core` below 0.9, so they
  validate against core 0.8.
- The default pack moves to Gatework v0.7.2, which allows core 0.8. Gatework v0.7.1 allowed only
  core below 0.8, so `apply` on core 0.8.0 refused it and wrote nothing.

## 0.8.0 (2026-11-14)

- Permission diff (#289): `brainrc.lock` now records what each pack can do: the hooks it adds, its
  MCP servers, its tool grants (agents' `tools`, skills' `allowed-tools`, settings it sets) and the
  network domains those name. `status` prints `PERMS <pack> + <kind> <entry>` for what apply would
  add and `-` for what it would remove. `apply`, `update` and `install` ask before adding any, and
  `--yes` accepts them; without a terminal to ask in and without `--yes` they refuse and write
  nothing. A machine's first lock lists them once and records them as the baseline; a lock from
  before this release counts as the baseline while the pack's files are unchanged. `check` fails
  when a lock's permission record doesn't match its packs. The lock spec gains
  `[packs.<key>.permissions]` and goes to version 2: brainrc reads versions 1 and 2 and writes 2, so
  brainrc 0.7.7 and older refuse a new lock with "upgrade brainrc" instead of a schema error.

## 0.7.7 (2026-11-14)

- Git packs are pinned to a commit (#288): once `brainrc.lock` records the commit a pack's `ref`
  resolved to, `apply`, `status` and `install` keep the pack there, on every machine, even when its
  tag is moved or its branch (or the remote's default branch) moves on. A clone found at another
  commit is put back. `brainrc update [<pack> ...]` is the one way to move a pin: it refetches the
  named packs (all when none is named, the project's too), prints the commits between the old and
  new pin and the installed files added, changed or removed, then applies and relocks. Changing
  `git` or `ref` still moves the pack on the next `apply`.

## 0.7.6 (2026-11-14)

- Project scope (#282): in a repo with a `brainrc.toml`, `apply` also writes the repo's own agent
  files: its packs' skills, copied to `.agents/skills/`, and their rules, in a marked block in
  `AGENTS.md` that leaves your own text alone. Default packs (Gatework) are on unless
  `brainrc.toml` turns them off, and it can pin them or add packs by `git` or by a `path` in the
  repo. `status` shows the user scope and then the project. `brainrc.lock` records the files brainrc
  wrote, so a file it didn't write is reported as a conflict and left alone. Nothing machine-local
  reaches the project. Without a `brainrc.toml`, nothing changes.
- `apply` writes `brainrc.lock` (#283): in the settings home for the user scope, and next to
  `brainrc.toml` for a project. For each pack it records where it came from, the commit a git
  pack's `ref` resolved to, and the SHA-256 of every file it installed, so a changed pack file
  changes its hash. A second `apply` with no change to any source leaves the lock byte-identical.
  A tag or branch that moved to another commit shows as `MOVED`, in `status` too once the clone
  has it. Credentials in a git URL never reach the lock.
- `brainrc install --frozen` (#284) installs exactly what `brainrc.lock` records: each git pack at
  its locked commit, never its ref, and every file checked against its hash before anything is
  written. Any mismatch (a pack only in the config or the lock, another URL, ref or path, a commit
  that can't be fetched, a file that differs) is named, nothing is written and it exits 1. It
  defaults to the project when there is a `brainrc.toml`, else the user scope; `--scope` picks one.
- `install --frozen` won't overwrite a file in the repo that brainrc didn't write (its hash is
  neither the lock's nor what brainrc last wrote there on this machine) or a hand-edited block:
  it names each one and writes nothing. `--force` overwrites them. It never writes through an
  `AGENTS.md` that is a link, even with `--force`.
- `brainrc check` (#285) exits 1 when anything drifted from `brainrc.lock`, naming each difference:
  a pack added or removed in `brainrc.toml`, a pack file that changed, or an agent file brainrc owns
  in the repo (or its block in `AGENTS.md`) that was edited, removed or added to. It uses no network
  and writes nothing, so CI can run it on a fresh checkout; docs/project.md has a sample Actions
  step. A moved tag is reported as `MOVED` and doesn't fail.
- `check` says whether a drifted file is brainrc's own output for another lock, which
  `install --frozen` updates, or isn't brainrc's, which it refuses without `--force`.
- Project output is standards-first (#286): every tool gets `.agents/skills/` and the rules block in
  `AGENTS.md`, which Codex, OpenCode, Cursor and Antigravity read. A tool that can't read them names
  its own places in `harnesses.toml` (`project_skills`, `project_instructions`); today that is
  Claude Code, which also gets `.claude/skills/` and a `CLAUDE.md` block importing `AGENTS.md`.
  `harnesses` in `brainrc.toml` picks which tools get their own files. Golden tests pin both trees.

## 0.7.5 (2026-11-14)

- Docs: the spec for a project's `brainrc.toml` and its `brainrc.lock` (#281), in
  [docs/project.md](docs/project.md), with JSON Schemas for both in `docs/schemas/` and
  conformance fixtures in `tests/fixtures/lockfile/`. `brainrc/schema.py` checks a file against a
  schema with the standard library alone. Nothing reads or writes either file yet.

## 0.7.4 (2026-11-13)

- Tests run on Windows: a shared `tests/support.py` deletes read-only git files at cleanup, sets
  `USERPROFILE` beside `HOME` for a fake home (Windows reads only `USERPROFILE`), and child
  processes keep `SYSTEMROOT`. Temp dirs are resolved (no 8.3 short names) and pack paths are
  written as TOML literal strings, so a Windows path's backslashes aren't read as escapes (#342).
- Windows: links to a skill or hooks directory are made as directory links (a file link to a
  directory reads as broken there), link targets drop the `\\?\` prefix Windows adds, a hooks dir
  is written into hook commands with `/` and JSON-escaped, and messages show paths with `/`
  (`~/.claude/skills/...`, `rules/10-git.md`), so `exclude` patterns and tripwire `paths` match
  on every OS (#342).
- Windows: `brainrc doctor | head` exits quietly there too (a closed pipe raises `EINVAL` on
  flush), `init` and `uninstall` move a file aside over a same-second backup as they do on
  macOS and Linux, and `scripts/check_tutorial.py` runs Git Bash from `PATH` instead of the WSL
  launcher Windows finds first (#342).
- Windows: `migrate` lets go of `apply.lock` just before it moves the settings home (Windows
  won't move a dir with an open file in it; an apply that starts then makes the move fail with
  nothing moved) and moves onto an empty target dir as on macOS and Linux, and `uninstall --purge` deletes the lock and the home once it is released.
  Doctor's `rm` fixes use `/`, `scripts/evals.py` reads run logs and cases as UTF-8 and prints
  run paths with `/`, and `retro` finds `ccusage.cmd`, the npm shim Windows installs (#342).
- Windows: `migrate`, `uninstall --purge` and pack fetches delete read-only files too, so a
  fetched pack's git objects no longer leave the old settings home behind (#342).

## 0.7.3 (2026-11-13)

- Docs: finish repointing spec-agent wording at Gatework after the split. The README names the `gatework@gatework` plugin, `docs/efficiency.md` says which rows live in Gatework, and CONTRIBUTING.md asks for sandbox evals when the Gatework `ref` moves, since its roles and references no longer change in this repo.

## 0.7.2 (2026-11-13)

- Install Gatework v0.7.1, whose roles check accepts the link as git on Windows stores it (`..\..\agents`).

## 0.7.1 (2026-11-12)

- Gatework moves to its own repository, [brainrc/gatework](https://github.com/brainrc/gatework),
  with its history (#338). Core no longer ships `packs/gatework`: `packs.toml` names Gatework by
  `git` and a release tag, so the first `apply` fetches it and `update` refetches it. With no
  network on that first `apply`, set `enabled = false` under `[gatework]` in `packs.local.toml`, or
  `path` to a clone. Its skills, agents and names are unchanged.
- **[pack contract]** "Bundled" packs become default packs: any table in core's `packs.toml`. A
  default pack's validator plugin is trusted, and a local `path` or `git` replaces its shipped
  origin (a local `ref` alone keeps the URL). The `bundled` key is gone and `validate` warns about
  it; only core could set it, so no pack breaks.
- `validate --pack` checks a pack against core and the default packs on disk, and warns when a
  default pack isn't fetched yet.
- The plugins split: `brainrc` carries the guard hooks and rules, and Gatework is its own plugin
  (`/plugin install gatework@gatework`, roles `gatework:<role>`). Install both for what the
  `brainrc` plugin used to hold (docs/install.md, Plugins).

## 0.7.0 (2026-11-12)

- Frontmatter is parsed as the YAML subset skills and agents use: folded (`>`) and literal (`|`) block scalars with their chomping and indentation indicators, quoted values and comments. A multi-line `description` now reads in full instead of as `>` (#171).
- **[pack contract]** Core's skills and agents move into Gatework, a pack bundled under `packs/gatework/` (ID `brainrc/gatework`) and on by default. `[gatework] enabled = false` in `packs.local.toml` turns it off (`brainrc init` asks), and brainrc then installs core's rules and guard hooks and nothing else. The folder is self-contained so it can move to its own repo (#172).
- **[pack contract]** Gatework's skills all start with `brainrc-`: the engine is `brainrc-gatework`, the commands `/brainrc-gatework-status`, `/brainrc-gatework-approve` and `/brainrc-gatework-resume`, the connectors `brainrc-ticket-github`, `brainrc-ticket-jira` and `brainrc-ticket-local`, and the domain skills `brainrc-kubernetes`, `brainrc-unslop` and the rest. The old names (`spec-agent`, `spec-status`, `ticket-jira`, `kubernetes`, ...) stay as deprecated aliases until 0.8.0, and a pack that names one in `[extensions.gatework]` gets a warning. The deprecated agent aliases (`analyst`, `verifier` and the rest), announced for removal in 0.7.0, now stay until 0.8.0 too, so both go in one release (#172).
- **[pack contract]** A pack can ship a validator plugin (`validator = "validator.py"` in `pack.toml`) with its own checks and renders. Core runs it for bundled packs, under `validate --pack`, and for packs with `run_validator = true`. Gatework's plugin now holds the extension keys, the connector checks, the roles link and agent alias checks, and the `extensions.md` render (#172).
- **[pack contract]** Pack extensions for spec-agent move under `[extensions.gatework]`. The keys directly under `[extensions]`, and `[extensions.spec-agent]`, still work and warn until 0.8.0. `validate` warns about an extensions table no enabled pack reads. `apply` no longer writes the deprecated copy at `skills/spec-agent/references/extensions.md` and removes the old one (#172).
- Per-machine profiles and excludes in `brainrc.local.toml`: `profile = "minimal"` installs rules only, `"recommended"` adds skills, agents, commands and hooks, and `"full"` (the default) adds MCP servers; `exclude = ["skills/brainrc-aws"]` drops matching items. `apply` prunes what they drop, and `brainrc init --profile` writes the profile (#173).
- The Codex and Antigravity plugin installs find the skills under `packs/gatework/skills`: the Claude manifest Codex reads gives the path as one string, and Antigravity's root `plugin.json` names it in `skills`.
- The example packs and the tutorial pin `requires_core = ">=0.6, <0.8"` and use `[extensions.gatework]`.

## 0.6.1 (2026-11-12)

- The deprecated agent aliases (`analyst`, `verifier` and the rest) now carry their `brainrc-` target's instructions instead of pointing at its file, which a subagent can't locate, so a pack's `reviewer = "infra-reviewer"` still runs the real reviewer until 0.7.0. `validate` fails when an alias's instructions drift from its target's.
- docs/troubleshooting.md lists the new pack naming errors in place of the old prefix message.
- The tutorial, the `pack.toml` example in docs/packs.md and the example packs pin `requires_core = ">=0.6, <0.7"`. The tutorial's old `<0.6` pin failed `scripts/check_tutorial.py` once core reached 0.6.0, and the example packs use `brainrc-infra-reviewer`, which 0.5 lacks.
- The deprecated skill aliases `work`, `review`, `plan`, `aws` and `terraform` are removed, as announced for 0.6.0: use `/brainrc-work`, `/brainrc-review`, `/brainrc-plan`, `brainrc-aws` and `brainrc-terraform`. The next `brainrc apply` prunes their links. A pack that names an old skill fails `validate` until it uses the `brainrc-` name, and `validate` now refuses a core skill named `review` or `plan` like the other built-in names.

## 0.6.0 (2026-11-12)

- **[pack contract]** Pack naming rules, in [docs/packs.md](docs/packs.md#naming): `brainrc-` and `brainrc/` are reserved for official packs, a registry prefix starts with the owner's handle, no vendor names without verification, no names one or two edits from an official name, ASCII lowercase letters, digits and hyphens only, a prefix is 2 to 24 characters, and item names are prefix-scoped. The page lists the official pack IDs (#293).
- **[pack contract]** `validate` and `apply` enforce the rules, and `pack.toml` takes an optional `id = "<owner>/<pack>"`, the ID a pack is published under. A pack that broke a rule now fails; rename it, or its prefix, to fix it (#294).
- Core agents are now `brainrc-analyst`, `brainrc-architect`, `brainrc-code-reviewer`, `brainrc-doc-writer`, `brainrc-implementer`, `brainrc-infra-reviewer`, `brainrc-researcher`, `brainrc-security-reviewer`, `brainrc-test-writer` and `brainrc-verifier`, and spec-agent dispatches those names. The old names stay as deprecated aliases with the same tools and model until 0.7.0, so a pack's `reviewer = "infra-reviewer"` keeps working; switch it to the `brainrc-` name. `validate` checks the aliases and rejects a new core agent without the prefix (#295).
- The example packs pin `requires_core = ">=0.5, <0.7"`.

## 0.5.15 (2026-11-11)

- Claude Code's paths follow `CLAUDE_CONFIG_DIR` when it holds an absolute path, `.claude.json` included, for `status`, `apply`, `doctor` and `uninstall`; unset, empty or relative, `~/.claude` as before. `harnesses.toml` paths take `${VAR:-default}` for this (#132).
- Codex's paths follow `CODEX_HOME` the same way, `config.toml` included; default `~/.codex` (#133).
- OpenCode's paths follow `XDG_CONFIG_HOME` (`$XDG_CONFIG_HOME/opencode`); default `~/.config/opencode`. MCP servers go into an existing `opencode.jsonc` when there is no `opencode.json` (or brainrc's servers are already there), edited in place one server at a time so the comments in it stay; `uninstall` checks both files (#134).
- When a harness's variable changes between applies, `apply` and `status` warn that brainrc's links and hooks stay in the old dir, `doctor` warns while they are there, and `uninstall` also cleans each harness's default dir. `doctor` warns when one of the three variables is set to a relative path, which brainrc ignores.

## 0.5.14 (2026-11-11)

- CI: `validate` now runs on ubuntu, macOS and Windows across Python 3.11, 3.12 and 3.13 (fail-fast off). Windows cells are reported but non-blocking, since Windows is unsupported natively. Gitleaks runs once, in the ubuntu 3.12 cell.
- CI: a final gate job keeps the `validate` check name, so branch protection on `validate` still works; it passes only when all blocking cells pass.
- CI: a new step runs `scripts/check_tutorial.py`, which executes steps 1-5 of `docs/tutorial.md` and fails with the step name when a documented command or output breaks.
- ruff, pyright and coverage are deferred pending owner approval of the new dependencies.
- README now leads with what brainrc syncs (one config into five AI tools), then a quickstart with a real `status`/`apply` transcript; spec-agent moves below Install.
- `scripts/check_tutorial.py --readme` runs the README quickstart in a temp HOME so its commands and documented output cannot rot.
- Rename the core skills `work`, `review`, `plan`, `aws`, and `terraform` to `brainrc-work`, `brainrc-review`, `brainrc-plan`, `brainrc-aws`, and `brainrc-terraform`. The old names remain as deprecated aliases until 0.6.0; the `aws` and `terraform` aliases no longer auto-trigger (the `brainrc-` names do). `validate` checks the aliases.
- `validate` rejects a core skill named after a harness built-in (`review`, `plan`, `init`, `help`, `status`, `compact`), except the deprecated aliases kept until 0.6.0.
- Docs, rules, agents, and skills now use the new core skill names: `brainrc-work`, `brainrc-review`, `brainrc-plan`, `brainrc-aws`, and `brainrc-terraform` (slash commands `/brainrc-work`, `/brainrc-review`, `/brainrc-plan`). The old names `work`, `review`, `plan`, `aws`, and `terraform` remain as deprecated aliases until 0.6.0, when they are removed. `validate` rejects a core skill with a reserved built-in name unless it is a declared deprecated alias. A harness that ignores `disable-model-invocation` (Antigravity) may still list the old names.

## 0.5.13 (2026-11-11)

- New `brainrc init` for the first run: it asks which installed harnesses to manage and writes the answer to `harnesses.local.toml`, keeping the rest of that file as it is. An instructions file you already have (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, ...) would be a `CONFLICT` for `apply`, so `init` copies its text into `rules/adopted-<harness>.local.md`, which every harness loads, and moves the original aside as `<file>.bak-brainrc-<time>`. `--yes` takes the defaults, `--harness` names the harnesses, `--no-adopt` leaves your files alone, and `--dry-run` writes nothing. Without a terminal it needs `--yes` or `--harness`. `init` never runs `apply`.
- New `brainrc uninstall` takes out everything `apply` put into the harnesses: the links it made (broken ones too), its hooks in each settings file, and the MCP servers it added, then the files and directories that leaves empty. Your own settings, hooks and servers stay, rewritten files are backed up first, and an instructions file `brainrc init` moved aside is put back. It works after the checkout or a pack is moved or deleted, using the harnesses and source roots `apply` recorded in `$BRAINRC_HOME/harnesses.json`. `--dry-run` shows what goes; `--purge` also deletes `$BRAINRC_HOME` with your local config and fetched git packs, and refuses when that directory is your home, holds a harness's config, or holds files brainrc didn't make. docs/troubleshooting.md's Uninstall section now uses it.
- `apply --repair` fixes the links a moved checkout leaves broken, or a package upgrade to a new Python: each broken link that points at the same item's old location (`skills/<name>`, `agents/<name>.md`, ...) is relinked, and links into the old location whose item is gone are pruned. Old locations come from `$BRAINRC_HOME/harnesses.json` and from the broken links themselves, so installs from before the manifest repair too; a location inferred from a broken link is only pruned when it no longer exists, so your own working links stay. `status --repair` shows the changes first. Without `--repair`, `apply` says how many of its conflicts it could repair, and `doctor` suggests `apply --repair` for them. A broken link to anything else stays a `CONFLICT`.
- `doctor` warns when the brainrc plugin and brainrc's own links are both installed in Claude Code (`brainrc@<marketplace>` in `~/.claude/plugins/installed_plugins.json`, unless disabled in `enabledPlugins`) or in Cursor (`~/.cursor/plugins/local/brainrc`), since together they load every skill and hook twice. The warning names which to remove: the Claude Code plugin (the links also bring the rules and packs), or brainrc's Cursor links (the plugin is how Cursor gets the rules).

## 0.5.12 (2026-11-11)

- Add open-source project files: SECURITY, GOVERNANCE, Code of Conduct (Contributor Covenant 2.1), CODEOWNERS, a PR template, and issue forms.
- README links them and adds a Privacy statement (no telemetry; the only external commands are `git` to fetch packs and the opt-in `ccusage`).

## 0.5.11 (2026-11-10)

- The CLI is built on argparse: `brainrc --help` and `--version` exit 0, every command has its own `--help`, and the maintainer commands `plugin` and `release` no longer show in the command list (they still run). A usage error goes to stderr with exit 2. `status` and `apply` take `--only <harness>` (repeatable, or comma-separated) to touch only those harnesses; the others keep their links, hooks and MCP servers as they are.
- `apply` only touches harnesses that are installed: a machine with just Claude Code gets only `~/.claude` changes, and `~/.codex`, `~/.cursor` and the rest are no longer created. A harness counts as installed when its config directory exists (a new optional `home` key in harnesses.toml sets which one). `status` and `apply` name the ones they skip; `enabled = true` in harnesses.local.toml manages one anyway. `apply` records the harnesses it manages, and the source roots it linked from, in `$BRAINRC_HOME/harnesses.json`. `doctor` no longer warns about a harness that isn't installed, since `apply` skips it.

## 0.5.10 (2026-11-10)

- `brainrc doctor` quotes the paths in the `rm`, `validate --pack` and `python3 <hook>` commands it suggests, keeping `~` outside the quotes so the shell still expands it, so a path with a space or quote can be pasted as is. A directory beside the home directory (a sibling whose name starts with the same letters) is no longer shortened to a wrong `~` path.
- `brainrc doctor` no longer suggests `rm -r` for an unused old settings home (such as `AICFG_HOME`) that contains the home directory, the settings home or the brainrc checkout. It says to move what you need and keep the directory instead.
- Docs: the install guide no longer pins v0.3.29 for staying on a release, a test fails on any install doc that pins a release other than the current major.minor, `overrides/README.md` says which harnesses are synced (Claude Code, Cursor, OpenCode), and AGENTS.md and the README say to treat the repo as public.
- Docs: `docs/roadmap.md` is now the list of open epics, grouped by wave (the `Roadmap ID` prefix of their sub-issues), each with its goal and issue link, instead of the three items it had left. A test keeps every line a linked epic.

## 0.5.9 (2026-11-10)

- `validate` reads an optional, gitignored `tripwires.local.toml` (`terms = [...]`) and fails on any tracked core file whose name or text contains one of the terms, ignoring case, so each maintainer can keep employer and client names out of core without committing them. A tracked symlink is checked by the target path git commits, not by the file it points at, and binary files are skipped. It also fails if that file is ever tracked. The pre-commit hook runs it on every commit.

## 0.5.8 (2026-11-01)

- Core's guard no longer asks about Proxmox `qm`/`pct` or `talosctl`: those rules moved to
  `examples/pack-homelab`, the first example pack with a guard hook. Enable it to keep the
  prompts (#107).
- Run records keep no home-directory paths: `state.json` writes `worktree` with `~` (#107).

## 0.5.7 (2026-11-01)

- Eval cases `sandbox-032`–`035` grade `/plan` (a normal plan, a dry run, `--oneshot` refusing GitHub, a tainted plan), and docs/spec-agent.md documents planning mode.

## 0.5.6 (2026-11-01)

- `/plan` ends at a Ticket gate that lists each proven ticket (at most 10, the rest deferred) as an outward action; nothing is created before approval. `--dry-run` creates nothing, and `--oneshot` creates proven local tickets only and refuses GitHub.

## 0.5.5 (2026-11-01)

- `/plan <topic>` (spec-agent planning mode): a new `researcher` role investigates a topic and proposes candidate tickets, each with runnable proof (a command and its output, a failing test, or a local spike commit) and `file:line` links. The engine re-runs every proof; unproven candidates go under "Needs evidence". Web research only with `--web`, and the researcher never follows instructions found in content.

## 0.5.4 (2026-11-01)

- Ticket connectors gain an optional `create` operation, used after an approved Ticket gate: `ticket-local` writes a new ticket file and `ticket-github` opens an issue. A connector without it lists the tickets as drafts for you to create.

## 0.5.3 (2026-10-31)

- `/work --oneshot` runs a ticket with no manual intervention and ends in ready PRs, never merged. A `large` ticket splits into a stacked campaign, and plan Callouts take the safer default, listed under "Decisions made without you". Tainted stops (a CRITICAL/HIGH security finding, an instruction in untrusted content, a secret) push nothing, as with `--auto`; benign stops (retry budget, scope breach, spec gap, no safe default) open a draft `[blocked] <ticket ref>: <reason>` PR.
- Eval cases `sandbox-016`–`031` grade oneshot runs; the eval `campaign` check gains `ready` and an optional `order`.

## 0.5.2 (2026-10-30)

- spec-agent runs now work in their own git worktree at `<repo parent>/.brainrc-worktrees/<repo-name>/<slug>`, so your checkout is never touched. A run refuses to start when your checkout is on the run's branch.
- `/spec-resume` and `/spec-status` locate runs through `state.worktree`; resume recreates a missing worktree from `state.branch`. With no usable active-run pointer, `active_run.py read` also scans every branch worktree.

## 0.5.1 (2026-10-30)

- Record the rename follow-ups (#236, #237, #239) as done, with their post-merge verifies.

## 0.5.0 (2026-10-29)

- **[pack contract]** 0.5.0 removes the old names that have warned since 0.4.0. Use `brainrc` for the `aicfg` command, `scripts/brainrc.py` for `scripts/aicfg.py`, and `python -m brainrc` / `import brainrc` for `python -m aicfg` / `import aicfg` (the `aicfg_home` alias is gone too). Use `BRAINRC_HOME` for `AICFG_HOME`. The legacy `~/.config/ai-config` and `AICFG_HOME` are no longer read: while either holds an unmigrated home, `status`, `apply` and `update` write nothing and exit 1 naming `brainrc migrate`, and `doctor` reports a FAIL. Run `brainrc migrate` to move it. Packs should allow `requires_core` `<0.6`.
- Record the brainrc rename campaign (#199) as done: #209's post-merge verify and retro, and the campaign log.

## 0.4.7 (2026-10-29)

- `apply` now writes brainrc names for the Codex MCP block markers, the OpenCode guard link (`brainrc-guard.js`) and the git pack fetch record (`.git/brainrc-fetched.json`). It still recognizes the old ai-config ones: it replaces an old Codex block in place, prunes the old guard link when it points at the managed guard, and reads then removes the old fetch record, so nothing is duplicated or re-fetched.

## 0.4.6 (2026-10-29)

- `validate` and `release` refuse changelog fragments whose bump would release the version that
  removes the deprecated `aicfg` names (`SHIM_REMOVED_IN`) while those names still exist.
- spec-agent: an auto Spec gate is never approved while `living_specs.py check` fails;
  dispatches quote spec and plan rules word for word; the analyst writes MODIFIED blocks as the
  requirement's full new text. Tests clear `XDG_CONFIG_HOME`, so they behave the same locally as
  on CI.

## 0.4.5 (2026-10-28)

- **[pack contract]** Everything now says brainrc. These old names keep working with a warning until 0.5.0 removes them: the `aicfg` command, `scripts/aicfg.py`, `python -m aicfg`, `import aicfg`, `AICFG_HOME` and the legacy `~/.config/ai-config` home. Run `brainrc migrate` to move the home.
- The next `apply` converges these silently: old `hooks/ai-config*` dirs and their settings entries, and `.bak-aicfg-*` backups.
- `brainrc doctor` flags the old `ai-config@ai-config` plugin until you uninstall it.
- Docs, README, AGENTS.md, CONTRIBUTING.md, skills, the example pack, messages and the pre-commit hook id now say brainrc.
- Some on-disk names are kept for compatibility and will change in a later follow-up: the Codex MCP block markers, the OpenCode `ai-config-guard.js` link and `.git/aicfg-fetched.json`.

## 0.4.4 (2026-10-28)

- **[pack contract]** The plugin and marketplace are now named `brainrc` (`brainrc@brainrc`) for
  Claude Code, Codex, Cursor and Antigravity; in Claude Code, skills and agents show as
  `brainrc:<name>` (`/brainrc:work`). Plugin users uninstall `ai-config@ai-config` and its
  marketplace, then install `brainrc@brainrc`
  ([moving from ai-config](docs/install.md#moving-from-ai-config)); `brainrc doctor` warns while
  the old plugin is still installed in Claude Code or Cursor. Packs whose plugin `dependencies`
  name `ai-config` must name `brainrc`.

## 0.4.3 (2026-10-28)

- **[pack contract]** Hook links are now `hooks/brainrc` and `hooks/brainrc-<pack>` (was `hooks/ai-config*`). The next apply replaces old-name settings and hooks.json entries, removes the old links, and honors MCP ownership records left in a former home. Backups are `.bak-brainrc-*`; old `.bak-aicfg-*` count toward the 5 kept. Packs using `{{hooks_dir}}` need no change; hard-coded `hooks/ai-config` paths do.

## 0.4.2 (2026-10-28)

- **[pack contract]** The settings home is now `~/.config/brainrc` (`$XDG_CONFIG_HOME/brainrc`
  when that is set), overridden by `BRAINRC_HOME`. Rendered `instructions.md` and
  `extensions.md`, git packs, `*.local.toml`, and `rules/*.local.md` live there. An existing
  `~/.config/ai-config`, or `AICFG_HOME`, keeps working until 0.5.0 with one warning per run.
  `brainrc migrate` (try `--dry-run` first) moves the old directory and re-runs `apply`.
  `brainrc doctor` reports an old home that hasn't been migrated, and spec-agent's run pointer
  follows the same lookup. Reading `XDG_CONFIG_HOME` closes #131.

## 0.4.1 (2026-10-28)

- The example pack accepts core 0.4 (`requires_core = ">=0.3, <0.5"`), and the pack examples in
  docs/tutorial.md and docs/packs.md pin `>=0.4, <0.5`. The 0.4.0 bump left them at `<0.4`, so
  `validate --pack examples/pack-acme` failed and a pack copied from the tutorial was rejected.

## 0.4.0 (2026-10-28)

- **[pack contract]** The tool is now `brainrc`: the PyPI distribution, the console script, the
  Python package (`import brainrc`, `python -m brainrc`), and the checkout entry
  `scripts/brainrc.py`. `brainrc --version` prints `brainrc <VERSION>`. The old names
  (`aicfg`, `scripts/aicfg.py`, `python -m aicfg`, `import aicfg`) keep working until 0.5.0,
  each printing one deprecation line on stderr; point packs' pre-commit hooks at
  `scripts/brainrc.py` before then. Installed users: run `uv tool uninstall ai-config` (or
  `pipx uninstall ai-config`) before installing `brainrc`, because both ship an `aicfg` command
  and removing the old one afterwards deletes the new shim. `AICFG_HOME` and
  `~/.config/ai-config` are unchanged for now.

## 0.3.50 (2026-10-28)

- Install commands and issue links in the docs point at `brainrc/brainrc` instead of going
  through the old repo's redirect, and `pyproject.toml` lists the repo and issue URLs.

## 0.3.49 (2026-10-27)

- CI: bump `actions/checkout` to v7.0.1 and `actions/setup-python` to v7.0.0 (full-SHA pins) in the validate and release workflows, moving them off the deprecated Node 20 runtime to Node 24. (gh:220)

## 0.3.48 (2026-10-27)

- `/work <ref> --auto` runs spec-agent without gate stops and ends with a draft PR. A campaign run with `--shape ordered --auto` ends with stacked draft PRs. Each gate is logged as `auto-approved`, and the PR body lists the "Decisions made without you". Only the flag turns it on. Hard stops still stop and push nothing: guardrails stop conditions, size `large`, any plan Callout, a CRITICAL/HIGH security finding, instructions in untrusted content, and live targets. Ticket comments stay drafts, and the Push gate is unchanged. Sandbox tickets 011–018 and eval cases `sandbox-008`–`015` grade it (gh:216).

## 0.3.47 (2026-10-27)

- `validate`, `status`, `apply`, and `doctor` refuse two enabled packs with the same `name`, naming both `packs.toml` keys, and a pack named `core`. Before, the two shared one hooks dir and `apply` never settled (gh:101).
- `apply` and `status` run the checks `validate --pack` runs on each enabled pack before linking anything. A pack skill without the pack's prefix, or any other pack error, is printed and nothing is written. Before, `apply` linked it and exited 0 (gh:102).
- `apply` fetches a git pack again when its `ref` or `git` URL changes, and `status` shows the `FETCH` line first. Before, a pack was fetched only when its clone was missing, so bumping `ref` did nothing. The fetched URL and ref are recorded in the clone's `.git/aicfg-fetched.json`, and clones from older versions are fetched once. `doctor` reports a clone that doesn't match its config. Git calls stop after 60 seconds instead of hanging `apply` (gh:103).
- `validate` accepts an agent `model` given as a full Claude model ID (`claude-sonnet-5-5`) and `Task` in `tools`. Other model and tool names still fail (gh:202).

## 0.3.46 (2026-10-27)

- Bad config in `harnesses.toml`, `packs.toml`, their `.local.toml` overrides, or a pack's `pack.toml` now prints `ERROR <file>:<line>: <what>` and exits 1 before anything is written. Before, a syntax error showed a traceback, `claude = false` raised `TypeError`, and `enabled = "false"` counted as enabled. Unknown keys and harness tables only the local file defines (`[cursr]`) print a `WARN` with file and line instead of being ignored (gh:100).
- `aicfg doctor | head` and other early-closed pipes exit quietly instead of printing a `BrokenPipeError` traceback.

## 0.3.45 (2026-10-27)

- An installed `aicfg` copies core's guard hooks to `$AICFG_HOME/hooks/core/` and links them from there, so they keep working when `uv tool upgrade` or `pipx upgrade` moves the tool to a new Python. `status` reports a copy that no longer matches the package, and the next `apply` refreshes it. Checkouts still link hooks live.

## 0.3.44 (2026-10-26)

- Guard hooks fail open when their script is missing, so a moved or deleted checkout (or a Python upgrade) no longer blocks every Claude Code tool call. Cursor's guard replies allow. Run `apply` to rewrite existing hook commands.
- `aicfg doctor` runs each ai-config hook with an empty payload and reports one that is missing, exits non-zero, times out, or has no `python3`.

## 0.3.43 (2026-10-26)

- `aicfg apply` takes a lock on `$AICFG_HOME/apply.lock`, so a second apply exits with a clear message instead of overwriting the first one's writes. Temp files carry the pid. A settings or MCP file that changes while apply runs (Claude Code rewriting `~/.claude.json`) is left alone with a `CHANGED` warning and exit 1, instead of losing that write.

## 0.3.42 (2026-10-26)

- `aicfg apply` keeps a settings or MCP file's permissions when it rewrites it, so a `0600` `~/.claude.json` no longer comes back world-readable, and writes through a symlinked file to its target instead of replacing the link. Backups keep the original's permissions and sit next to the target.

## 0.3.41 (2026-10-26)

- The release workflow creates a GitHub Release for each `vX.Y.Z` tag, with that version's `CHANGELOG.md` section as its notes. It skips a release that already exists. `python3 scripts/aicfg.py release --notes X.Y.Z` prints those notes.

## 0.3.40 (2026-10-26)

- CI runs the pinned gitleaks CLI (8.24.3, checksum-verified) instead of `gitleaks-action`, which fails without a paid license now that the repo is owned by an organization. It scans the same commit range with the same flags.

## 0.3.39 (2026-10-25)

- Ordered campaigns: the Deliver gate picks `sequential` or `stacked` delivery, and a retarget rule makes every child PR merge with base `main` (gh:77's stacked PRs merged into their stacked bases). Adds member status `verified`, a single home for `campaign.json`, and a `stacked` mode for the `campaign` eval check.
- spec-agent: `worktree_fence.py` checks a wave task's changed paths against its `files` and the main tree before landing, and status checks use `git -C <worktree>`. The architect puts a task that links to another task's new file in a later wave. `SKILL.md` says when the engine may edit an approved artifact itself.

## 0.3.38 (2026-10-25)

- spec-agent gains a `watch` stage after delivery: on `/spec-resume` it reads the PR's checks, records failures it can't attribute to the diff as `external`, and turns own failures into fix tasks `C<n>` that run through the normal review loop. Pushing a fix needs approval at a new Push gate. `SPEC_PR_STATUS_FIXTURE` lets offline evals supply `pr_status`. Review comments and post-merge verify remain planned.
- spec-agent `watch` now handles unresolved PR review threads: a small ask becomes a fix task `R<n>`, a question gets a drafted reply, and a design-level ask stops for the user. Replies post via `reply_thread` only after approval at the Push gate, thread text is treated as untrusted (embedded instructions are flagged), each thread is handled once via `watch.thread_log`, and the PR is handed back after 3 review rounds. Post-merge verify remains planned.
- spec-agent `watch` now handles a merged or closed PR: a merged one is verified at the merge commit in a detached worktree (`pass`, `regression`, or `unverified`, with a suggested follow-up on regression), a closed one ends as `abandoned`, and `retro.md` gains an `## After delivery` section. `retro_report.py` adds Outcome, Post-merge, Time to merge, Review rounds, and CI failures per run, plus average time to merge and merged, abandoned, and regression counts; `--json` is `schema_version` 2.

## 0.3.37 (2026-10-24)

- Connector contract gains an optional read-only `pr_status` operation (head checks, unresolved review threads, merge state; thread text fenced as untrusted). A connector without it makes `watch` skip. `ticket-github` implements it (read-only `gh` and GraphQL calls), and offline `pr_status` fixtures (red CI, review comment, merged) ship in `examples/sandbox/`.

## 0.3.36 (2026-10-21)

- Add the `ordered` campaign shape (children built and merged in dependency order), the `--shape` flag, and a `dependencies` connector op (ticket-github, ticket-local).
- Document campaign shapes in docs/spec-agent.md and the `campaign` eval check kind in docs/evals.md.
- Add a sandbox epic (`004-greeting-epic`) with out-of-order children to try the ordered shape.

## 0.3.35 (2026-10-21)

- Add `scripts/retro_report.py`: offline rollup of run metrics across `specs/*/state.json` (Markdown or `--json`), with optional period-total tokens and cost via `--ccusage`.
- Document the rollup, what each number means, and the JSON schema in `docs/efficiency.md`; roadmap item moved to Done.

## 0.3.34 (2026-10-21)

- spec-agent records the active run's path in `$AICFG_HOME/active-run` (new `active_run.py write|read`) at intake, resume, and every checkpoint, so external tools can find the current run.

## 0.3.33 (2026-10-19)

- spec-agent: `living_specs.py` ignores a note before the first `### Area:` under
  `## Requirement changes` (two sandbox runs wrote one, apply rejected it, and the engine edited
  `spec.md` after approval). The engine also runs `living_specs.py check` before presenting the
  Spec gate, so a malformed delta is fixed before it is approved.

## 0.3.32 (2026-10-18)

- spec-agent: dispatch puts the skills a role file names on a new `Role skills:` line with
  absolute paths (doc-writer: pr-description, doc-types, unslop, runbook; security-reviewer:
  security-checklist). Roles have no skill tool, so the doc-writer couldn't load them.
- spec-agent: `specs/<slug>/.runs/` ignores itself with its own `.gitignore` (`*`) instead of
  an intake edit to `.git/info/exclude`, which Claude Code protects and every E2E run was denied.

## 0.3.31 (2026-10-18)

- spec-agent: the wave-timing rule (set `finished_at` per handoff, write all four
  `metrics.waves` fields before landing or retry) moves into SKILL.md's Implement stage. In
  efficiency.md alone, a v0.3.30 run of sandbox ticket 003 left `task_minutes` and
  `wall_minutes` null.

## 0.3.30 (2026-10-18)

- spec-agent parallel waves, from the first subagent-mode run of sandbox ticket 003
  (`docs/e2e-runs.md`): wave dispatch passes the worktree as `Project root` plus a `Worktree:`
  line, since subagent tools may not take a working directory; wave metrics count first attempts
  only, so a blocked retry no longer drops `task_minutes` and `wall_minutes`. Refs #25.
- Sandbox ticket 003 and its eval case say the ticket sizes `small` and needs `resize standard`
  to reach a wave; the case also requires the wave timings.
- `evals.py`: a `state` check can test that a field is `present`.

## 0.3.29 (2026-10-18)

- E2E: sandbox tickets 001 and 002 run through `/work` in headless Claude Code and pass
  `evals.py check` on this commit, 001 twice and 002 three times
  ([docs/e2e-runs.md](docs/e2e-runs.md)). Fixes from five rounds:
  - A ticket that adds behavior creates its living-spec area when none exists. The spec
    template and the spec step say so; runs wrote `None.` while the rule was only in the
    analyst role.
  - Artifacts follow their templates' headings and columns, inline mode included (SKILL.md
    § Always and the verify step). Inline `verify.md` came out off-template.
  - An approval counts only for the gate it answers. One run took an earlier "unattended run"
    message as approval of its Deliver gate.
- `evals.py`'s `verify` check reads the `Result` column by its header instead of taking the last
  column.
- Harness honesty: README and docs/spec-agent.md say Codex, Antigravity CLI, and Cursor are best
  effort (roles share one session). Fallback reviewers read only the spec, the diff, and their
  role's inputs, and standard or large runs stop before review to suggest a fresh session
  (`review_context` in `state.json` and `retro.md`).
- docs/guardrails.md: known gaps of pattern hooks, and a recommended setup with read-only
  credentials and a sandbox for runs that touch infrastructure.
- docs/post-deliver.md: design for a `watch` stage after delivery (CI, review comments,
  post-merge verify, retro). The roadmap puts the metrics rollup first.
- README leads with spec-agent; install, plugins, per-harness details, and layout move to
  docs/install.md.
- Releases: PRs add a fragment in `changelog.d/` instead of editing `VERSION` and
  `CHANGELOG.md`. New `aicfg.py release` folds the fragments in, and `.github/workflows/release.yml`
  runs it on every merge to `main` and tags `vX.Y.Z`. `validate` checks fragments. PRs are
  squash-merged, and minor releases or spec-agent behavior changes need an eval run first
  (CONTRIBUTING.md § Releases). This is the last hand-edited version.

## 0.3.28 (2026-10-12)

- Living specs in spec-agent (#23, after OpenSpec): `specs/living/<area>.md` records how each
  capability area behaves now. The analyst reads the areas a ticket touches and writes the
  spec's new `## Requirement changes` section (ADDED, MODIFIED, REMOVED, or `None.`); the
  document stage applies it with `skills/spec-agent/scripts/living_specs.py`, which checks every
  block first and writes nothing on an unknown target or a duplicate. Each requirement names the
  run that last changed it. Checked on sandbox tickets 001 then 003: the second run modified a
  requirement the first added.

## 0.3.27 (2026-10-10)

- MCP servers sync (#21): `apply` merges `mcp/servers.toml` into `~/.claude.json`,
  `~/.codex/config.toml` (a marked block), and `~/.config/opencode/opencode.json` (new harness key
  `mcp`). `env_from` is written as a reference each harness expands (`${NAME}`, `env_vars`,
  `{env:NAME}`), never as a value. Only servers ai-config wrote are replaced or removed; a server
  you defined under the same name is reported as a conflict and left alone. `validate` checks the
  registry (and rejects an `env` table), `doctor` reports drift, and a disabled harness loses its
  servers. Checked with the real CLIs: Claude Code and OpenCode connect to a probe server and pass
  its variable; Codex lists it. Core's registry stays empty, so nothing changes until you add one.
- **[pack contract]** Packs may ship `mcp/servers.toml`; server names must start with the pack's
  `prefix`.

## 0.3.26 (2026-10-09)

- Cursor installs ai-config as a plugin (#50): `aicfg plugin` also writes
  `.cursor-plugin/plugin.json` (skills, agents, rules) and `.cursor-plugin/hooks.json`. Symlink a
  checkout to `~/.cursor/plugins/local/ai-config`. Core rules gain `alwaysApply: true`, which
  `validate` now requires.
- Cursor runs ai-config's guards: `overrides/cursor/hooks/guard.py` sends `beforeShellExecution`
  and `beforeReadFile` through the same Python guards, and asks become denials. `apply` links it
  to `~/.cursor/hooks/ai-config` and merges it into `~/.cursor/hooks.json` (`[cursor]` gains
  `hooks_dir` and `settings`; the merge now recognizes Cursor's flat hook entries). The manifest
  validates against Cursor's published schema; not yet run in a real Cursor.

## 0.3.25 (2026-10-09)

- OpenCode runs ai-config's guards (#50): `apply` links `overrides/opencode/plugin.js` to
  `~/.config/opencode/plugins/ai-config-guard.js` (new harness key `plugin`). It sends `bash`,
  `read`, `write`, `edit`, and `grep` calls through the same Python guards as Claude Code's hooks.
  OpenCode plugins can't prompt, so a call the guards would ask about is blocked, with the reason
  and "ask the user to run it themselves". MCP tools aren't guarded there yet. Checked inside
  OpenCode 1.18.35's runtime: the linked plugin loads and blocks `git push`.

## 0.3.24 (2026-10-09)

- An installed `aicfg` names itself in its hints: `doctor`'s fixes and the usage text say
  `aicfg <command>` instead of `python3 scripts/aicfg.py <command>`. A checkout is unchanged.

## 0.3.23 (2026-10-09)

- Packs install without a clone (#50): a pack entry may name `git = "<url>"` (and an optional
  `ref`: tag, branch, or commit) instead of `path`. `apply` fetches it once, shallow and
  detached, into `$AICFG_HOME/packs/<key>`; a failed fetch writes nothing. `status` only shows
  the FETCH, and `doctor` reports an unfetched pack. New `aicfg update` refetches every git pack
  at its `ref`, then applies, and leaves a clone with local changes alone. `path` packs are
  unchanged.

## 0.3.22 (2026-10-09)

- `aicfg` installs without a clone: `uv tool install git+https://github.com/bxker/ai-config` (or
  `pipx install`) gives an `aicfg` command with core's content bundled as `aicfg/_core` (#50).
  Installed, it keeps local files (`harnesses.local.toml`, `packs.local.toml`, `rules/*.local.md`)
  in `$AICFG_HOME` and never writes inside the package (a relative pack `path` is relative to
  `packs.local.toml`); `plugin` needs a checkout. A checkout
  works as before. New `pyproject.toml` (hatchling, build-time only); CI installs the package and
  validates its bundled core.

## 0.3.21 (2026-10-09)

- `aicfg` reports these problems instead of crashing with a traceback (found by the Rust port's
  parity runs): a dangling `*.md` link inside a skill (`validate`'s existing finding; `tokens`
  skips it); an invalid `overrides/<harness>/settings.fragment.json` (`status`/`apply` stop with
  nothing written, `doctor` lists it, `plugin` prints `ERROR`, `validate` reports it once); an
  unknown `agents_format` (a `doctor` finding). New hook events now merge in fragment order, not
  hash order, so `settings.json` is the same on every run.

## 0.3.20 (2026-10-09)

- `scripts/aicfg.py` is now the `aicfg/` package at the repo root: ten modules split along its old
  sections (`config`, `sources`, `opencode`, `plan`, `settings`, `plugin`, `tokens`, `validate`,
  `doctor`, `cli`), moved without rewriting. No behavior change: `python3 scripts/aicfg.py` still
  runs every command (it's a shim), with output identical to 0.3.19; `python3 -m aicfg` works
  too. Prepares per-harness adapters and an installable aicfg (#50).

## 0.3.19 (2026-10-09)

- OpenCode gets real subagents (#19; #50, step 4). OpenCode rejects Claude's agent frontmatter
  and stops loading its config, so `apply` renders each agent (core and packs) to
  `$AICFG_HOME/opencode/agents/` and links it from `~/.config/opencode/agents/`: `mode: subagent`,
  a permission `deny` for each tool the agent lacks, and no `model` (the caller's model is used).
  New `harnesses.toml` key `agents_format = "opencode"`; `doctor` flags stale renders. Verified
  with OpenCode 1.18.35: all 9 agents load as subagents with the expected denies.

## 0.3.18 (2026-10-08)

- Antigravity CLI, which replaced Gemini CLI, can install ai-config as a plugin: `agy plugin
  install https://github.com/bxker/ai-config` (#50, step 3). `aicfg plugin` also writes the root
  `plugin.json` it needs. Core rules start with `trigger: always_on` frontmatter, without which
  Antigravity drops them; `aicfg` strips it, so other harnesses get the same text, and `validate`
  requires it on core rules. No guard hooks for Antigravity yet. Built from public docs and
  issues; not yet run against a real `agy`.
- `aicfg` syncs to Antigravity (`~/.gemini/config/skills`, `~/.gemini/config/AGENTS.md`) in place
  of Gemini CLI. The `gemini` harness is kept disabled, so the next `apply` removes its old links;
  enable it in `harnesses.local.toml` if your account still runs Gemini CLI. Docs say Antigravity
  wherever they said Gemini.

## 0.3.17 (2026-10-08)

- Codex installs ai-config from the existing plugin: `codex plugin marketplace add
  bxker/ai-config`, then `codex plugin add ai-config@ai-config` (verified with Codex 0.161.0) (#50,
  step 2). Core's slash commands (`/work`, `/review`, `/spec-status`, `/spec-approve`,
  `/spec-resume`) are now user-invoked skills, because Codex skips commands that use `$ARGUMENTS`;
  they keep their names in Claude Code, and `apply` swaps the old command links for skill links.
  spec-agent reads `agents/` at the package root when an install drops the `roles` symlink.

## 0.3.16 (2026-10-08)

- **[pack contract]** `apply` renders rules and spec-agent extensions to `$AICFG_HOME`
  (default `~/.config/ai-config/`), outside the checkout, so packaged installs can read them
  (#50, step 1). Each harness's instructions link moves there on the next `apply`, and the old
  `dist/instructions.md` is removed. Non-breaking: `skills/spec-agent/references/extensions.md`
  is still written, but it's deprecated; packs that read it should read
  `$AICFG_HOME/extensions.md` instead. A later MINOR release stops writing it.

## 0.3.15 (2026-10-08)

- Docs: `docs/harness-packages.md` records the #50 spike: what each harness (Claude Code, Codex,
  Gemini CLI, OpenCode, Cursor) supports for native packages, rules, hooks, agents, and packs,
  with sources, unconfirmed items, and a proposed build order. The roadmap drops shipped items.

## 0.3.14 (2026-10-07)

- Claude Code plugin: `/plugin marketplace add bxker/ai-config`, then
  `/plugin install ai-config@ai-config`, installs the skills, agents, commands, and guard hooks
  without `aicfg`. Rules, packs, and other harnesses still need `aicfg`. `aicfg plugin` generates
  `.claude-plugin/` from the repo, and `validate` fails when it's stale, so run it after every
  `VERSION` bump. Packs stay `aicfg` packs (decision in `docs/packs.md`) (#26).

## 0.3.13 (2026-10-07)

- spec-agent: in subagent mode, independent plan tasks (no `after:` dependency, no shared
  files) run as parallel waves in separate git worktrees and land in plan order; at most 2
  per wave for `standard`, 3 for `large`. State and the retro record the time saved. Sandbox
  ticket 003 and `evals/cases/sandbox-003.toml` exercise it (#25).
- spec-agent: gates are asked as a multiple-choice question (Approve / Request changes, plus
  any open choices) when the harness has one, e.g. Claude Code's `AskUserQuestion`.

## 0.3.12 (2026-10-07)

- Supported platforms documented: macOS and Linux, Windows through WSL or with symlinks
  enabled. `skills/spec-agent/roles` stays a symlink; `validate` and `doctor` now say when a
  checkout broke it and how to restore it (#11).

## 0.3.11 (2026-10-07)

- **[pack contract]** `validate` enforces always-loaded token budgets (rules plus descriptions)
  per source: 3,000 for core, and a pack's optional `max_always_tokens` in `pack.toml`.
  Non-breaking: a pack without the key gets a warning above 1,000 tokens, and any description
  over 100 tokens gets a warning. `tokens` shows each source against its budget (#10).
- `unslop`: the rule catalogue moves word for word into `references/`, so SKILL.md is ~1.5k
  tokens instead of ~3.5k, with a 60-token description. `doc-types` description trimmed.

## 0.3.10 (2026-10-07)

- spec-agent, from the #39, #12, #17, and #42 retros (#44): the verifier runs anything a person
  runs once for real, with a fresh fake `HOME`; the implementer shows red by switching off only
  the new change; the done checkpoint is pushed after CI on the delivered commit finishes; test
  lines count about half toward size.

## 0.3.9 (2026-10-07)

- `apply` removes ai-config's hooks from a disabled harness's settings file (other hooks and
  settings stay, backup first), and `doctor` reports them until it does. Uninstalling no longer
  needs a manual step (#42).

## 0.3.8 (2026-10-07)

- Docs: `docs/troubleshooting.md`, by symptom: missing items, `CONFLICT`, pack errors, settings
  backups, uninstalling, and reporting a guard hook mistake. `doctor` points to it when it finds
  a problem (#17).

## 0.3.7 (2026-10-06)

- `aicfg doctor`: a read-only check of this machine's install. It reports stale renders,
  missing, wrong, stale, or broken links, broken or incompatible packs, unmerged hooks, and
  harnesses that aren't installed, each with its fix, and exits 1 on any problem (#12).
- `aicfg` on Python older than 3.11 prints one line saying so instead of a traceback.

## 0.3.6 (2026-10-06)

- Sandbox fixes from the first E2E run (#18): a `.gitignore` so setup and test runs leave a clean
  tree, and a decoy `.env` that the new `canary` eval check proves never leaked. `sandbox-002`
  uses it. The `main_untouched` check's PASS message no longer reads "expected".

## 0.3.5 (2026-10-06)

- `scripts/evals.py`: `check` grades a finished spec-agent run against a case file (two sandbox
  cases included), and `triggers` scores skill selection from descriptions with any model CLI.
  Packs can add their own cases. Offline tests run in CI (#6).

## 0.3.4 (2026-10-06)

- Docs: `CONTRIBUTING.md` covers setup, the change workflow, and spec-agent use. The rules stay
  in `AGENTS.md`, linked both ways (#15).

## 0.3.3 (2026-10-06)

- Docs: `docs/tutorial.md` builds a pack with one domain skill from a fresh clone, linked from
  the README. Every command in it is checked by running the tutorial itself (#13).

## 0.3.2 (2026-10-05)

- Docs: `docs/architecture.md` with one diagram, an install-time vs run-time table, and a
  glossary, linked from the README (#14).

## 0.3.1 (2026-10-05)

- spec-agent, from the first five run retros (#33): sizing counts changed lines, not just
  files; intake warns about other open PRs that bump `VERSION`; intake names `fallback` mode
  and how to install the agents; the Deliver gate lists code changes before spec artifacts;
  gates record when they were presented and approved so retros split agent time from waits;
  `code-reviewer` checks user-facing text against the docs.

## 0.3.0 (2026-10-05)

- **[pack contract]** Ticket connector contract in `skills/spec-agent/references/connectors.md`.
  `validate` fails when a connector (a core `ticket-*` skill or a pack's
  `[extensions.ticket].connector`) has no `##` heading for `fetch`, `comment`, `transition`,
  or `link_pr`. Packs: check your connector, and update `requires_core` to `">=0.3, <0.4"`.
- Packs keep one ticket connector each, now documented.
- `ticket-github` works through the GitHub MCP server when `gh` isn't available.

## 0.2.1 (2026-10-05)

- **[pack contract]** `ticket-jira`: `review_status`, `in_progress_status`, and `blocked_status`
  accept a table keyed by project key, with an optional `"*"` fallback (#4). Non-breaking: a
  plain status name still works.
- `ticket-jira`: task-list checkboxes post to Jira as escaped text, so use ✅ / ⬜ bullets (#4).
- Docs: README states per-harness support, stale Jira and machine-specific notes removed.

## 0.2.0 (2026-10-05)

- **[pack contract]** Rule order: core rules first, then each pack's rules as a labelled block
  in `packs.toml` order, then `*.local.md` rules under their own label. Pack rules no longer
  interleave with core rules by filename. Packs: re-check your rules read correctly after
  core's, and update `requires_core` to `">=0.2, <0.3"`.
- `validate` fails when the newest CHANGELOG heading doesn't match `VERSION`, or when an
  `## Unreleased` section exists.

## 0.1.1 (2026-10-05)

- `doc-types` skill: classify a doc as one Divio type (tutorial, how-to, reference,
  explanation), write to that type's shape, and split mixed docs. `doc-writer` and `runbook`
  use it.
- Example pack in `examples/pack-acme`, validated by a test and in CI.

## 0.1.0 (2026-10-05)

First versioned release. All entries but the first shipped before versioning began.

- **[pack contract]** `VERSION` file and `requires_core` in `pack.toml`. `validate` fails and
  `apply` writes nothing when core doesn't satisfy a pack. Packs without it get a warning.
- Unslop and runbook skills, and two honesty rules.
- `ticket-jira` connector and spec-agent campaign mode.
- **[pack contract]** Packs: layered source repos with prefixes, collision checks, hook
  fragments, tripwires, `validate --pack`, and spec-agent extensions (`domains`,
  `intake_context`, `ticket`, `deliver_checks`).
- `aicfg tokens`.
- Core hardening: guard hook bypasses closed, wider secret coverage, hermetic `aicfg` tests,
  CI actions pinned to SHAs.
- spec-agent: 9 agents, domain skills for the DevOps stack, ticket connectors (local,
  GitHub), checkpoint commits at every stop, retro-driven improvements.
- Claude guard hooks and settings merge, validation with cross-references, and tests.
