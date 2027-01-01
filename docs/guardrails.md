# Guardrails

Layered, so no single layer has to be perfect.

| Layer | Where | Enforced by | Covers |
|---|---|---|---|
| Rules | `rules/30-guardrails.md`, `40-security.md` | model instructions, every tool | approvals, untrusted input, secrets |
| Workflow | Gatework's `skills/brainrc-gatework/references/guardrails.md` | engine | gates, stop conditions, retry budget, scope fence, environment targets |
| Role scoping | `agents/*.md` `tools:` | Claude Code / OpenCode | reviewers and planners can't edit code |
| Hooks | `overrides/claude/hooks/` | Claude Code harness | prompts/blocks regardless of what the model decides |
| Repo | `.pre-commit-config.yaml`, CI | git / GitHub | gitleaks, validation, no home paths |

## Claude Code hooks

**`guard_outward.py`** (Bash and `mcp__*` tools) → asks for confirmation before:
- git push, `reset --hard`, `clean -f`, `branch -D`, including with global options
  (`git -C dir push`); `gh` writes (PRs, issues, releases, repo, secrets, workflow runs,
  `gh api` writes, GraphQL mutations)
- MCP tools pinned with annotations ([pin-mcp](mcp.md#pin-their-tools)) by their hints: read-only
  runs with no prompt, destructive or open-world asks, and a hint never covers a tool whose name
  sends, deletes or reaches people (`send_message` asks even when marked read-only). Others: when the name contains a write verb
  (`create_pull_request`, `addCommentToJiraIssue`, `slack_send_message`, …), except on local-only
  servers (memory, sequential-thinking, context7)
- package/image publishing, `docker login`
- `terraform|tofu|terragrunt` apply/destroy/import/taint/force-unlock, state surgery, workspace delete
- `kubectl` mutations (apply, delete, patch, scale, exec, rollout restart, …), `helm`
  install/upgrade/uninstall/rollback: **dry runs pass through**
- `argocd app sync|delete|rollback|…`, `flux reconcile|suspend|…`
- AWS CLI writes (create/delete/put/update/terminate/invoke/…, `s3 cp|mv|rm|sync`) and secret reads
  (`secretsmanager get-secret-value`, `ssm get-parameter --with-decryption`)
- migration tools and `psql` writes against **non-local** databases
- host reboot/poweroff. Proxmox `qm`/`pct` and `talosctl` are in the [homelab example pack](../examples/pack-homelab/README.md).
- `rm -rf` in any flag spelling

A pack adds its own deny and ask rules in `pack.toml`, under its `[scope]`, and this hook enforces
them with the same unwrapping; a pack's deny wins over any ask ([guard rules](packs.md#guard-rules)).

Every guard reads a command through one reader, `read_command` in `guard_common.py` (#511): it finds
the simple commands that would run, past wrappers (`sudo`, `env X=1`, `timeout`, `nohup`, `stdbuf`,
`ionice`, `setsid`, `chrt`, `taskset`), quotes, `$'…'`, line joins, reserved words (`if`, `{ … }`)
and variables the command set (`G=git; $G push`, `P+=it`, an array `A=(git push); "${A[@]}"`, `printf -v`, the word of `${C:-…}`, `${C=…}` or `${C:+…}`, with `$1` and `$@` unset). It reads what a command hands to a shell too:
`sh -c '…'`, `eval`, `$(…)`, backticks, `echo '…' | sh`, and a heredoc or here-string fed to a
shell, and text echo, printf or a heredoc writes to a file that the command then runs (`sh x.sh`,
`sh < x.sh`, `cat x.sh | sh`, `./x.sh`, `. x.sh`, `make` for a Makefile, `python3 x.py`) or that
runs by itself (`~/.bashrc`, fish's `config.fish`, `.git/hooks/*`, `.husky/*`).
A heredoc fed to a program that doesn't run it is text (`cat > notes.md <<'EOF'`). A rule
matches the program and its words, never a quoted argument of a program that takes it only as text:
an echo's words, a search's pattern, a commit message (`git commit -m "docs: gh pr create"` and
`rg "git push" docs` pass). A command the reader can't read (an unclosed quote or substitution) is a
hard stop, `unreadable`. Read-only and offline commands (plan, validate, template, lint, diff, get,
describe) are not prompted; `--dry-run=none` counts as a real run.

**`guard_secrets.py`** (Read/Write/Edit/MultiEdit/Grep/Bash):
- deny writing credential-shaped content (AWS key IDs and secret keys, GitHub, GitLab,
  Anthropic/OpenAI, Slack, Google, Stripe keys, JWTs, private keys); the matched value is never echoed
- deny writing secret files: `.env*` (except `.example`/`.sample`/`.template`/`.dist`), `.envrc`,
  `.netrc`, `.aws/credentials`, `.docker/config.json`, `.kube/config`, `.pgpass`, `.npmrc`, `.pypirc`
- ask before reading or grepping them, including Bash commands that name one (`cat .env`,
  `--env-file=.env`)
- ask before writing a file git runs: a hook in `.git/hooks/` (a submodule's too) or `core.hooksPath`,
  or a config file (`.git/config`, a worktree's or submodule's, `~/.gitconfig`,
  `$XDG_CONFIG_HOME/git/config` or `~/.config/git/config`, `/etc/gitconfig`),
  with an edit tool or a Bash command that names one and isn't a plain read (`cp x .git/hooks/pre-commit`,
  `git log --output=.git/hooks/pre-commit`, a heredoc into one, `cp x ~/` or `cd ~ && cp x .gitconfig`),
  case and globs included, each simple command from the folder its `cd`s leave it in; and before `git config` (also `git -C dir config`, `git -c k=v config`) sets a key that names a program or pulls in more config: by how the key ends
  (`…command`, `…program`, `…helper`, `…driver`, `…pager`, `…proxy`, `…editor`, …), every `alias.*`
  and `pager.*`, `include.path`, or `--edit` (`http.proxy` and `color.pager` don't count); and before
  `git init` or `git clone` with `--template`

**`check_mcp_pins.py`** (SessionStart, on startup and resume) → warns when an MCP server's tools changed
after you approved them, the "rug pull" case. `brainrc pin-mcp` starts each stdio server brainrc
installs for Claude Code, lists its tools, shows what changed, and on your yes records a hash of
each tool definition in `$BRAINRC_HOME/mcp-pins.json`. At session start the hook lists the
pinned servers' tools again and, for any tool changed, added or removed, shows a warning and
tells the model not to call those tools until you re-run `pin-mcp`. It fails open: no pins, a
server that won't start, or one that doesn't answer within 4 seconds (all servers in parallel)
warns nothing, but a server left unchecked three sessions running is named to you. Each run
writes its duration to `mcp-pins.last.json`. Tool names reach the model only when they are plain
identifiers. Servers start in your home directory for both `pin-mcp` and the hook, so a check
doesn't depend on the project. HTTP servers aren't pinned, since brainrc has no network code;
`apply` names every stdio server whose tools aren't pinned and drops the pins of servers it no
longer installs. The hook starts its own copy of each pinned server next to Claude Code's.

All three are stdlib Python, tested in `tests/test_hooks.py` and `tests/test_mcp_pins.py`.
Harness permission modes still apply.

A step is approved once. Core's rules (`rules/10-git.md`, `rules/30-guardrails.md`) tell the model
not to ask in chat for a step the hook will ask about, or that an active Gatework run's gate
approved, so a push outside a run is approved once, by the hook. Messages
to people and public posts, which no hook sees, are still asked about in chat.

### Tiers and allow rules

Each step the guard finds has a tier (E34):

- **Hard stops** ask in every mode, and nothing covers them: force pushes (`--force`, `-f`,
  `--force-with-lease`, `+refspec`), pushes to origin's default branch however it's spelled
  (`feat:heads/main`), pushes to tags or other refs, `--tags`, `--mirror` and any long option the
  guard doesn't know (git takes `--del` for `--delete`), refs the shell or git expands (`@`, `{a,b}`,
  `$B`, globs), a bare `git push` that config can widen (`remote.origin.push` or `mirror`,
  `push.default = matching` in any config file git reads or in `git -c`), remote branch deletes (`:branch`, `--delete`), `reset --hard`, `clean -f`, `rm -rf`, Terraform/OpenTofu
  apply and destroy, `kubectl` and `helm` writes, Argo CD and Flux changes, AWS writes and secret
  reads, migrations and SQL writes on non-local databases, publishing, releases, `gh` secrets,
  repos, workflows, issues, `gh api` writes, merging, closing or commenting on a PR, and every
  deny, and an MCP tool that merges, deletes, publishes, sends, replies, forwards, comments, invites
  or shares (a tool that only gets, lists or searches isn't one). So is anything the guard can't read for sure, such as a push when it can't tell origin's
  default branch (`git remote set-head origin --auto` records it).
- **Tier 2** asks unless an allow rule covers it: MCP writes, a non-draft PR, `git branch -D`, a
  push to another remote, to a protected name (`main`, `master`, `develop`, `release/*`, …) or with
  options the guard doesn't know.
- **Tier 1** is routine and runs with no prompt (logged as an allow) in balanced mode, the default:
  a push of a branch of yours to `origin` that isn't the default or a protected name, with no
  force or delete (`git push`, `git push -u origin feature`, `git push origin HEAD`), and
  `gh pr create --draft` with no reviewer, assignee or other repo. The default branch is read from
  git (`refs/remotes/origin/HEAD`), never assumed.

A command runs with no prompt only when every simple command in it is tier 1, allowed or harmless
(`cd`, `echo`, and `git add`, `commit`, `status`, `fetch`, `log`, `diff` and `show` with no option
outside a short safe list, so `git fetch --upload-pack=…` or `git diff --output=…` isn't harmless),
it substitutes no command and redirects only to `/dev/null`; otherwise the tool's own permissions decide, as before. A push after a `cd`
the guard can't follow, or run through `sudo`, `env` or `VAR=value`, isn't tier 1.

Allow rules come from packs (`[[guard.allow]]`, [guard rules](packs.md#guard-rules)) and from your
own `guard.local.toml` in the settings home, never committed:

```toml
[guard]
mode = "balanced"   # strict, balanced (default) or trusted: see Modes below
log = true          # the decision log below

[[guard.allow]]
match = "gh pr create"
reason = "I open ready PRs on my own repos"
scope = { remotes = ["github.com/acme/*"] }
```

An allow's words match the command's from the start, one for one, each a glob: `gh pr create`
covers `gh pr create --title x` but not `gh pr edit 12 --title create`, and later words are open,
so name the command up to the part you trust. After a target runner (`make`, `npm`, `just`, …)
(also `uv`, `go`, `cargo`, `poetry`, `pip`, `bundle`, …) only a short list of options that change
output or speed may follow (`make -j4 -k -s`, `npm --silent --if-present`, `go test -count=1`); any
other option, any other word, or anything after `--` needs the allow to spell it out. So `make test`
covers neither `make test deploy` nor `make test -f other.mk`, `npm run test` covers neither
`npm run test --node-options=...` nor `npm run test -- --watch` (allow `npm run test -- --watch` for
that), and `go test` doesn't cover `go test /tmp/x`, though each still trusts what the repo's own
`test` target runs.

An allow never covers a program that runs a command, file or package it's handed (`ssh`, `bash`,
`xargs`, `mosh`, any interpreter of a family brainrc knows, whatever build or version its name
carries (`python3.13t`, `py3`, `ipython`, `node-22`, `php-cgi`, `truffleruby`, `cscript`), `java`,
`tsx`, `awk`, `npx`, `uvx`, `pipx`, …), nor a word anywhere in it that does (`npm exec`,
`pnpm --filter web dlx`, `yarn workspace web node`, `npm create <pkg>`, `docker-compose run`,
`heroku run`, and `exec`, `ssh`, `shell`, `console`, `attach`, `rsh`, `enter` or `run-command` where a
subcommand goes on any program but a search, file or target tool: `doctl compute ssh`, `lxc exec`;
`grep -rn exec src` and `make shell` aren't). Programs are compared by name, so `npm.cmd` is `npm` and
`pip3.12` is `pip`. It names what `uv run`, `go run`, `poetry run`, `pipenv run`,
`conda run`, `bundle exec`, `dotnet run`, `nix run`, `docker run` and `bun` run exactly:
`uv run pytest`, never `uv run *` (which would cover `uv run /tmp/x.py`), `poetry run bash` or
`poetry run uv …`, and with no option before it that brainrc can't classify (`uv run --python 3.12 x`,
`bun --cwd web x`): spell such a command out with no glob, or leave it to ask. An install names its
packages (`npm install left-pad`, `pip install -r requirements.txt`), never a glob (`npm install *`,
`npm in *`, `npm link *`, `pip install *`, `bundle add *`, `apt-get install *`, `brew tap *`, nor a
package manager's subcommand that updates or links them, after an option too, like `npm up *`,
`npm --prefix web update *` or `bundle update *`), since install scripts run as you. `npm run *`, `make *` and `just *` are fine,
since they run the repo's own scripts and targets; `npm run x` and other scripts named like an exec
word need asking.

A `tool` allow names one MCP server, and one that names its tools by glob (`mcp__acme-jira__*`,
`mcp__acme-jira__get*`) covers only reads: tools whose name starts with get, list, search, read
and the like and has no word anywhere that can change something (`get_update`, `find_replace`,
`list_sync`, `get_rerun`, `view_mark_read` and `query`, which can run any SQL, aren't reads), called
with no HTTP method but GET, HEAD or OPTIONS (under `method`, `verb` or `type`), no body, file or
upload under a key named for one (`body`, `post_body`, `payload_json`, `files`, but not
`max_body_length` or `output_file`; and `raw`, `input` or `text` on a fetch tool), no method override
(`?_method=DELETE`) and no GraphQL mutation in any field, and SQL that calls only functions known to
read, unqualified or from `pg_catalog` (`count`, `coalesce`, …). Some reads have such a word in them
(`list_workflow_runs`, `get_lock_status`, `list_invites`): name each in its own allow, as you name
each write tool you trust (`mcp__acme-jira__create_issue`). `validate` refuses a glob with a change
word in any part (`mcp__acme__create_*`, `mcp__acme__*_create`), which covers nothing. Tool names
are a stopgap: pinned annotations ([#413](https://github.com/brainrc/brainrc/issues/413)) are the
lasting answer. No allow covers a tool whose name merges, deletes, publishes, sends, reviews or
reaches people (reply, comment, message, email, mention, call, invite, share, react, …), a call
whose input names people anywhere, nested too (attendees, guests, invites, participants,
recipients, members, emails, contacts, users, assignees, organizers, collaborators, channels,
chats, threads, rooms, spaces, owners, approvers, audiences, webhooks, handles, `to`, `send_to`, `cc`,
`bcc`, `with`, but not settings like `channel_type` or `sms_enabled`), or has a field whose whole value
is one or more addresses or numbers (`Bob <bob@acme.example>`, `tel:+14155550100`, ten or more digits
under a phone or number key; an address inside free text, or in a commit trailer such as a
`Co-Authored-By:` or `Signed-off-by:` line, doesn't count), a
change to an event or a booking or appointment
unless every notification field in the call says none (`notificationLevel`, `sendUpdates`,
`sendNotifications`), or SQL that isn't a plain read. SQL is a read only when every statement starts
with SELECT, SHOW, DESCRIBE, VALUES, EXPLAIN (not ANALYZE) or WITH and has no word or built-in
function that writes or reaches out (INTO, DELETE, `dblink_exec`, `net.http_post`, `pg_notify`, …),
quoted or not (`"lo_export"(…)`), read every way a dialect could (`#` as a comment or an operator, a
backslash as an escape or not).
Every string under an argument named like `sql` or `statement` is checked, and so is every one
named like `query`, `command`, `script`, `native`, `text` or `input` on a database's tool, lists
included. On another tool such a string is SQL when it starts with a statement word and doesn't read
as English ("update the docs", "call me later") under every dialect reading: English words in a
comment, a string, a name or an alias (`CALL it`, `ANALYZE us.orders`, `DELETE payroll a`) don't
count, and a DELETE reads as English only by such a word (`Delete the old branch`). SQL is then a plain read or
it asks. A named allow for a SQL tool trusts every function
the database defines, which can write. A scoped allow is checked in the folder the command runs in,
after any `cd`, and never covers a command pointed elsewhere (`--repo`, `-R`, `--context`, `--profile`).

`apply` renders it with the packs' rules into `guard-rules.json`; a mistake in it stops `apply`
rather than loosening anything. A deny beats an ask beats an allow; the message and the log name
the allow that let a step through (`allow:local`).

### Modes

| Mode | Tier 1 | Tier 2 | Hard stops and denies |
|---|---|---|---|
| `strict` | asks | asks; allows don't count | ask or deny |
| `balanced` (default) | runs | asks unless an allow covers it | ask or deny |
| `trusted` | runs | also runs inside a Gatework run whose gate approval is live and verified (signed, under 24 hours old), in that run's checkout; asks elsewhere | ask or deny |

No mode loosens a hard stop or a deny. Switch with
[`brainrc guard mode`](commands.md#brainrc-guard-mode), which takes effect at once (no `apply`);
the guard always asks before that command runs, and tool calls can't write `guard.local.toml` or
`guard-rules.json` (`guard_secrets.py` denies it), so the agent can't switch modes for itself.
`brainrc status` prints the mode and where it comes from, `balanced (the default)` included.

### Gate approvals

A Gatework run lists the outward steps it will take at its Deliver gate (push this branch, open
this draft PR) and asks you to approve them with
[`brainrc gate approve`](commands.md#brainrc-gate-approve), which names every step. The guard
always asks about that command, in every mode, wherever its words appear in a command, piped into
a shell or wrapped in `python3 -c` included, and about code that reaches its gate or guard module
or its CLI (`from brainrc import gate`, `from brainrc.cli import main`). The one exception is a
command whose every part only reads or prints text (`git commit -m`, `git log`, `grep`, `echo` with
no pipe into anything else, no redirect into a file and no option such as `git grep -O` that runs a
program), where the words can only be prose. Your yes there records the steps in the run's
`state.json` with an HMAC signature under `gate.key` in the settings home, and the hook lets each
step through once, exactly as written, inside the run's checkout, for 24 hours, in any mode. So
three asks become one.

Anything else still goes through the tiers above: a step that isn't on the list or was already used,
a hard stop (never covered), a record that is missing, older than 24 hours or can't be read, or one
whose signature doesn't verify, such as an approval the agent wrote into `state.json` itself. The
secrets guard refuses any tool call that reads or writes `gate.key` or `gate-used.json`, or names
the settings home in `Bash` or `Grep`, or searches, copies or globs a folder above it (`grep -r . ~/.config`,
`cat ~/.config/*/gat*`), reading a relative path such as `.` from the call's folder. A search with no path (`rg x`, `grep -r x`, `find -name k`, `Grep` with no path) walks that folder, and `cd`, `pushd`, `$PWD`, variables the command sets and wrappers such as `nice`, `timeout`, `env` and `xargs` are followed from segment to segment. `rg`, `fd` and `ag` skip hidden folders, so they're refused above the settings home only when the way down has no hidden folder or they're told to walk them (`--hidden`, `-u`, `fd -H`, or a `RIPGREP_CONFIG_PATH`). After a `cd` the guard can't follow (`cd "$(x)"`), a search with no path or a relative one asks (`gate-file-unsure`). That stops an agent's file tools, not a program it writes:
like every hook, this is a check on the agent's tool calls, not a sandbox.

### Decision log

Every deny, ask and allow the two guards make, in any tool, goes to `$BRAINRC_HOME/guard-log.jsonl`, one
JSON line each: the time, the tool (`claude`, `cursor`, `codex`, …), the rule's id (`git-push`,
`secret-file-read`, `pack:acme`, …), the decision, the repository (its `origin`) and up to six
words the rule matched. It never holds the whole command, a file's contents or anything shaped like
a token. Past about 1 MB it moves to `guard-log.jsonl.1`, replacing the one before.
[`brainrc guard stats`](commands.md#brainrc-guard-stats) counts it by rule and tool, which shows the
asks worth turning into allows. `BRAINRC_GUARD_LOG=0` turns it off for a process; a log that can't be
written is skipped and never changes a decision. `brainrc uninstall --purge` deletes it.

## Review by risk

People review what is high-stakes and let routine changes merge on green checks (E35). One table,
`CLASSES` in `brainrc/risk.py`, sorts paths into classes, and nothing else defines one:
`brainrc risk --table` prints it with its patterns.

| Level | Classes | Review |
|---|---|---|
| high | `hooks`, `guard-rules`, `install`, `sources`, `ci-release`, `review-rules`, `secrets`, `pack-schema` | a person, always: CODEOWNERS names the maintainer for exactly these paths |
| medium | `dependencies`, `templates`, and `code` for any path in no class | the usual review |
| low | `docs` (plain prose and images only), `tests`, `examples` (under a test path only data files stay low, such as JSON, YAML, TOML, Markdown or text fixtures; any other file a diff adds or changes is test code, medium) | may merge on green checks |

The levels follow the guard's tiers above: high is a hard stop, medium tier 2, low tier 1. A diff
gets the highest level of any path it touches, a renamed file counting under both names, so a
one-line hook change is high. High covers what runs or installs code on someone's machine: the
hooks and the shipped copies of them, the adapters that write hook entries, what installs and
updates packs and from where, CI and release (and the workflow and pre-commit templates people
copy), and the tests of all of these, which take their subject's class. Shipped templates and
`mkdocs.yml` (which can name Python hooks) are medium.

A diff is also high when it changes a pack's `[guard]` tables in `pack.toml` (`pack-guard-rules`)
or adds a file the secrets guard treats as a credential (`credential-file`), and at least medium
when it changes a low Markdown file beyond plain prose (`doc-code`: a line it adds or takes out
that holds code in any form, a fence, an indented block or inline code, an HTML tag, a URL with or
without a scheme, or a command such as `curl`, a pipe into a shell or a package install, or any
line inside a code block, since people copy those; changelog fragments and `dev/specs/` may use
inline code), adds or changes a
docs file that isn't Markdown or an image (`doc-files`), when it adds or changes test code (`test-code`: any file under a test path that isn't a known data
file, so a compiled module, a binary or a script in any language counts; a person reads every test
change, so a test-only PR never auto-merges), deletes test files (`deleted-tests`), takes out more test definitions than it adds
(`removed-tests`), adds to a test file lines that skip or narrow tests, patch out the runner, its
asserts, a test or a result, reach into the runner's frames or memory, or end the run (`os._exit`,
`os.exec*`, `atexit`, an exit at import, a test defined again under a name already used, an empty
`load_tests`: `skipped-tests`), changes, moves out of discovery
or takes out any line of an existing test file or adds a `return` inside a test it already had
(`edits-tests`),
has a changelog fragment that asks for more than a patch release, read as the release reads it
(`release-bump`), or is `large` (over 400 changed lines or 25 files). `review-rules`
holds the table, CODEOWNERS and their tests, so no change can lower its own level and merge
unreviewed.

[`brainrc risk`](commands.md#brainrc-risk) prints the verdict with its reasons, and `--json` is
what CI and Gatework read.

On pull requests, `.github/workflows/risk.yml` labels each one `risk:low`, `risk:medium` or
`risk:high`, and its run summary gives the grade. It runs on `pull_request` (GitHub restricts
`pull_request_target` on public repos by default) and grades with the base commit's `brainrc risk`,
never running the PR's code. A PR runs its own copy of the workflow, though, and any workflow
with write access can relabel it, so the label is advice: nothing may trust it, auto-merge
included, until labelling moves to a run that only main's copy controls (for example
`workflow_run`). The PR files check fails a PR that edits a workflow, an action or
`scripts/risk_pr.py` unless it carries `risk:high`, but that check runs as the PR has it too, so
it catches a workflow that stops labelling by mistake, not a deliberate change. A fork's PR is graded but not labelled: its
token can't write. While the repo's auto-merge setting (`allow_auto_merge`) is off, that setting
is the reason the run gives for leaving every PR to a person. Once it is on, the workflow turns on
squash auto-merge only for a PR that is low, ready (not a draft), from a branch of this repo, by an owner of the repo (or
an agent working as one), aimed at the default branch, and without the `needs-human` label, and
only when that branch requires the `validate` check from GitHub Actions, so GitHub waits for green.
Anyone, an agent included, may add `needs-human` to keep a PR for a person. Each run turns
auto-merge off before it grades, and again whenever the outcome isn't to turn it on, failing if it
can't, so a new push, a higher grade, the label or an API error stops a pending merge. If GitHub's
API refuses both of those calls, auto-merge from an earlier grade stays on and the failed run is
the only sign, so a red `risk` run on an open PR wants a look. A separate
job, in an `auto-merge` environment only main may use, holds the fine-grained `AUTO_MERGE_TOKEN`;
without it the workflow only labels. Every merge to main cuts a release, an auto-merged one too,
which is why a fragment asking for more than a patch is medium.

The `validate` check runs the tests through `scripts/check_test_run.py`, which fails unless
unittest itself reported the run complete and passing, with at least as many tests as the base
commit less the test definitions the diff takes out. A test file that exits early or empties the
suite can't turn it green, so neither the grading nor the check alone has to catch every trick.

## Auditing what agents load

`brainrc audit` lists, per harness, every skill, agent, command, rule, hook and MCP server brainrc
puts there: the pack it came from, that pack's commit, the item's sha256 (a directory's is the hash
of its files' paths and hashes), and whether it's installed now. Then come each pack's permissions
from `brainrc.lock` and each MCP server's tool pins. `--json` prints the same for a security
review or a script. It reads only (no network, nothing written); paths under ~ are written with ~,
URLs lose any user name, password, query and fragment, the value after a token, key, secret,
password or auth flag in a server's arguments is shown as `…`, and server environments are named,
never read. A rule counts as installed once the rendered instructions hold it, and an MCP server
once brainrc's own record says it wrote it.

## Known gaps

The hooks match command text. They catch accidents and skipped gates, not a model (or a
prompt-injected ticket) set on getting around them. Matching text can't close these gaps:

- **Aliases and wrappers**: `k delete …`, `tf apply`, a `Makefile` target, a shell function.
- **Indirect execution**: a script, test, or build step that mutates internally
  (`python deploy.py`, `go run ./cmd/migrate`, a `boto3` or Kubernetes client call).
- **MCP tools with no verb in the name** (`batch`, `run`, `execute`) and no pinned annotations,
  and MCP servers that are themselves write-capable. A server's annotations are its own claim: the
  guard trusts the ones you pinned, and the session-start check names any that change.
- **Credentials already in the environment**: if the shell has an admin AWS profile, a kube
  context with cluster-admin, or a Terraform backend it can write, one missed pattern is
  enough to change real infrastructure.

A pack's `path` and `host` [guard rules](packs.md#guard-rules) close part of this for Claude Code:
they compile into its OS sandbox, which refuses the read, write or connection whatever program
makes it, once `sandbox.enabled` is on. The sandbox covers Bash and what it starts, not the Read
tool or web fetches, which follow permission rules.

So the hooks are a seatbelt. What stops a write is the **credentials**: a run should hold none
that can apply, mutate a cluster, or write to a cloud account.

### Recommended setup for runs that touch infrastructure

1. **Read-only credentials by default.** Gatework's live evidence (plan, diff, describe) needs
   reads only (`targets` in `state.json`). Give runs credentials that can do nothing else:
   - AWS: a dedicated profile that assumes a role with `ReadOnlyAccess` (or a narrower
     `ViewOnlyAccess` plus the specific reads you need). Export only that
     `AWS_PROFILE`; keep admin profiles out of the run's shell and `~/.aws/config` if you can.
   - Kubernetes: a kube context whose user is bound to the built-in `view` ClusterRole, in a
     separate kubeconfig (`KUBECONFIG=~/.kube/ai-readonly`). `view` can't read Secrets.
   - Terraform/Terragrunt: plan with the read-only role and `-lock=false`, against a backend
     the role can read but not write. Applies happen in CI (Atlantis, Spacelift, a pipeline)
     after merge, with credentials the agent never sees.
   - GitHub: a fine-grained token limited to the repos in play, without admin or
     workflow-write scope. Deliver needs only contents and pull-request write.
2. **Sandbox the run.** Run the harness in a devcontainer, VM, or the harness's own sandbox
   (Claude Code's sandboxed Bash, Codex `workspace-write` sandbox mode), with only the
   read-only credentials mounted and network egress limited to what the run needs.
3. **Keep write paths out of reach.** Production kube contexts, state buckets, and break-glass
   roles should not exist on the machine the agent runs on. If they must, use a separate OS
   user or profile for agent sessions.
4. **Hooks still on.** They catch the honest mistakes early and prompt before outward actions,
   which keeps the Deliver gate meaningful.

With this setup, a bypassed hook produces an access-denied error rather than a change.

## Gaps by tool

Most tools other than Claude Code can't ask, so a guard's ask becomes a refusal there. Tier 1 steps
(a push of your own branch, a draft PR, a step an allow rule covers) pass with no prompt, and a
tier 2 refusal says how to allow it with a `[[guard.allow]]` rule. A hard stop is refused
everywhere, whatever the mode or rules.

| Tool | Tier 1 | Tier 2 | Hard stop |
| --- | --- | --- | --- |
| Claude Code, Junie | allow | ask | ask or deny |
| Codex, Copilot, Gemini CLI | allow | deny | deny |
| Cursor | allow | deny | deny |
| Devin, Kiro, OpenCode | passes (no objection) | block | block |
| Antigravity | allow (your settings decide) | `force_ask` | `force_ask` or deny |

OpenCode runs the same guards through a plugin (`overrides/opencode/plugin.js`), with one
difference: a plugin can't prompt, so anything the guards would ask about is blocked, and the
model is told to ask you to run it yourself. A pack's [guard rules](packs.md#guard-rules) apply
under its `[scope]`, judged from the bash tool's `workdir`, else the session's directory, and a
pack's deny reads as a refusal. MCP tools get the outward guard too: OpenCode names them
`<server>_<tool>`, so the plugin asks OpenCode which servers are connected and matches the longest,
and the guard reads the call as `mcp__<server>__<tool>`. Run in a real OpenCode (1.19.6). A pack can ship its own
OpenCode plugin as `overrides/opencode/plugin.js`; `apply` links it beside core's, and the lock
records it with the pack's hooks ([packs](packs.md#layout)).

Cursor runs them through `overrides/cursor/hooks/guard.py` on `beforeShellExecution` (both
guards) and `beforeReadFile` (secrets), from `~/.cursor/hooks.json` (`brainrc`) or the plugin's
`.cursor-plugin/hooks.json`. Cursor's `ask` was reported broken and reads accept only allow or
deny, so ask becomes deny there too. A pack's [guard rules](packs.md#guard-rules) apply under its
`[scope]`, judged from the event's `cwd` (else the first workspace root), and a pack's deny reads as
a refusal, not as a call to ask you. File writes and MCP calls aren't guarded in Cursor: it has no
reliable pre-write hook. Not yet run in a real Cursor: it is tested with payloads shaped like the
hook input in the [`cursor-hooks`](https://www.npmjs.com/package/cursor-hooks) types.

Codex runs them through `overrides/codex/hooks/guard.py` on `PreToolUse`, from
`$CODEX_HOME/hooks.json`: shell commands get both guards, MCP tools the outward guard, and
`apply_patch` the secrets guard (each file it adds or changes, with its added lines). Codex's
`PreToolUse` takes only allow and deny, and treats an ask as a failed hook that lets the call run,
so ask becomes deny there too. A pack's guard rules apply under its `[scope]`, judged from the
payload's `cwd`; Codex names an MCP server's tools with its `-` turned into `_`, and a rule matches
either spelling. Codex runs a hook only after you trust it: open `/hooks` in Codex once after
`brainrc apply`. Until then it skips the hooks without a word, `codex exec` included. Hosted tools
such as web search don't reach the hook. Run in a real Codex (0.172), shell, `apply_patch`, code
mode and MCP calls alike.

Antigravity runs them through `overrides/antigravity/hooks/guard.py` on `PreToolUse` for
`run_command`, from `~/.gemini/config/hooks.json`, where brainrc's hooks sit under their own entry,
`brainrc`. A guard's ask replies `force_ask`, which prompts even for a command you allowed before,
and a deny replies `deny`. With no objection it replies `allow`, which Antigravity's docs define as
handing the call on to the next hook or the default policy, so your own permission settings still
decide; it is not `auto_approve`. In headless `agy -p`, which can't prompt, an ask ends as a deny. A
pack's guard rules apply under its `[scope]`, judged from the command's `Cwd`, else the first
workspace path. File tools and MCP tools aren't guarded there yet: the docs don't name their
arguments or how MCP tools are called. Not yet run in a real Antigravity: it is tested with payloads
shaped like the docs' `run_command` example.

Five more tools run them through their own `overrides/<tool>/hooks/guard.py`, each turning its
tool's call into Claude Code's (#307 to #312). None has been run in the live tool yet: each is
tested with payloads shaped like its docs, and where the docs don't name a tool's arguments the
guard reads the likely fields and lets anything else through.

- **GitHub Copilot** (`~/.copilot/hooks/brainrc.json`, `preToolUse`): shell (`bash`, `powershell`)
  gets both guards, `view` reads and `create` or `edit` writes the secrets guard. It replies
  `permissionDecision: deny`; Copilot acts on no ask, so ask becomes deny. MCP calls aren't
  guarded: the docs don't say how Copilot names them. Copilot denies a call whose `preToolUse`
  hook fails, so the hook is written as `bash`, never run by PowerShell, and it lets the call
  through when it can't run (no `python3`) or can't read the call.
- **Devin Local** (`~/.config/devin/config.json`, `PreToolUse`): `exec`, `read`, `write`, `edit`
  and `mcp__<server>__<tool>`. It replies `decision: block`, so ask becomes a block. Its payload
  has no working directory, so a pack's `[scope]` is judged from `$DEVIN_PROJECT_DIR`.
- **Kiro** (`~/.kiro/hooks/brainrc.json`, `PreToolUse` on every tool): `execute_bash`, `fs_read`,
  `fs_write`, `str_replace` and `mcp_<server>_<tool>`. A command hook blocks by exiting non-zero
  with the reason on stderr, so ask becomes a block, and the guard exits 0 for anything it can't
  read, and when there's no `python3`: a failure would block the call. Kiro CLI loads
  `~/.kiro/hooks` as global hooks.
- **JetBrains Junie** (`~/.junie/config.json`, `PreToolUse`): Claude Code's tool names, so its
  calls reach the guards as they are, and it replies `decision: ask` or `deny`, so an ask stays an
  ask. Junie runs hooks from your user config only, not a project's.
- **Gemini CLI** (`~/.gemini/settings.json`, `BeforeTool`, off by default): `run_shell_command`,
  `read_file`, `write_file`, `replace` and `mcp_<server>_<tool>`. It replies `decision: deny`, so
  ask becomes deny.

Kiro and Gemini CLI name an MCP tool `mcp_<server>_<tool>`, and a server's name may hold `_`
too, so their guards split the name by the servers in the tool's own MCP config (user and
project), the longest that fits.

Amp has no command hooks: its only hook point is a TypeScript plugin API, which brainrc doesn't
write yet, so Amp gets your instructions and MCP servers but no guard.
