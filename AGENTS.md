# Instructions for AI assistants editing this repo

Treat this repo as **public**: it is the source of truth for the owner's AI harness config,
and anything committed here can be read by anyone.
These rules apply to human contributors too. Setup and PR workflow: [CONTRIBUTING.md](CONTRIBUTING.md).
[docs/enforcement.md](docs/enforcement.md) names the check behind each rule; a new rule needs a row there.

- Never add secrets, tokens, personal emails, internal hostnames, or absolute
  paths like `/Users/<name>`. Use `~` and environment variable *names*.
- Keep it generic: no employer or client names, internal tools, project keys, or account
  details. That content belongs in a pack (`docs/packs.md`); examples here use "acme".
  List your own such terms in `tripwires.local.toml` (`terms = ["..."]`, gitignored):
  `validate` and the pre-commit hook then fail on any tracked file that contains one.
- Skills: `skills/<name>/SKILL.md` (in a pack: core ships none; the default pack, Gatework, is
  [brainrc/gatework](https://github.com/brainrc/gatework)) with frontmatter `name` (must equal the
  directory name) and `description` (what it does and *when* to use it).
- Agents: `agents/<name>.md` (also in a pack) with frontmatter `name` (must equal the file stem),
  `description`, and optional `tools`.
- Commands (packs only): `commands/<name>.md` with frontmatter `description`; use `$ARGUMENTS`.
  Core ships slash commands as skills with `disable-model-invocation: true` and `argument-hint`.
- Rules: `rules/NN-topic.md`, concatenated in filename order, each starting with
  `trigger: always_on` frontmatter (Antigravity needs it; `brainrc` strips it). Keep them
  harness-neutral (no tool-specific syntax like `@imports`).
- Domain skills (`skills/<stack>/`) follow: Validate (offline commands) / Conventions /
  Review checklist / Never without approval. Gatework's live in brainrc/gatework, registered in
  the Domains table of its `skills/brainrc-gatework/SKILL.md`.
- Agents: frontmatter `model` is `haiku|sonnet|opus|inherit`; keep `tools` least-privilege.
- Keep the `brainrc/` package (run as `scripts/brainrc.py`) and hooks stdlib-only (Python 3.11+);
  `hatchling` in `pyproject.toml` is build-time only. A new guard rule needs a risky sample and a
  safe near miss in `tests/guard_samples.py` (a pack's rule: `samples` and `near_misses` in
  `pack.toml`; a pack's guard hook: its own tests, see `docs/packs.md#pack-tests`).
- Open, read and write text files with `encoding="utf-8"`: Windows defaults to cp1252.
- Keep files short: they are loaded into model context. Rules load every session.
- Gatework's specs directory in this repo is `dev/specs/`: run folders, `living/` and campaigns
  go there, not in a root `specs/`.
- After changes, run `python3 scripts/brainrc.py validate` and `python3 -m unittest discover -s tests`.
- Workflows pass actionlint, and workflows and actions pass `zizmor --offline .github`; a
  `# zizmor: ignore[...]` says why on its line.
- Every PR adds one fragment, `changelog.d/<branch>.md` (`bump:` + bullets, see its README).
  Don't edit `VERSION` or `CHANGELOG.md`: the release workflow folds fragments in and tags on merge.
  CI's PR files check (`scripts/check_pr.py`) fails otherwise; label a docs-only PR `no-changelog`.
  Any skip, `noqa`, `type: ignore` or `pragma: no cover` you add says why on the same line.
- Don't edit `dist/`, `.claude-plugin/`, `.cursor-plugin/`, `plugins/`, or the root `plugin.json` and
  `package.json`; they're generated (`python3 scripts/brainrc.py plugin`).
