# Campaign gh:124 · pack index and pack evals (E21)

## 2026-11-29T18:22:54Z · engine · Campaign gate · dry run
`/brainrc-work --campaign gh:124 --shape ordered --dry-run`

- Prerequisite: E15 part 2 is on `main` (pack API 1.0 in v0.8.40, `dev/specs/` in v0.8.41).
- Members: #186, #187, #319, #320, #321, all open and unassigned. Skipped: #333 (verified vendor
  packs), left for Gate C by the maintainer's brief.
- Shape: `ordered` (given; the epic body says ordered). Dependency source: `none`: no links
  between the children, so the order is the epic's sub-issue order.
- Order: 1 #186 evals for packs · 2 #187 pack index, `search` and `add` · 3 #319 tiers and
  signing · 4 #320 publish scanner · 5 #321 badges.
- Repos: #186, #187 and the `add` side of #319 in brainrc/brainrc; the signing workflow of #319
  in brainrc/packs; #320 and #321 in brainrc/index.
- Delivery: `sequential` (the epic body). Child N branches from child N-1; child 1 from `main`.
- No cycle, no link outside the epic. No playbook or parameter table (ordered shape).
- Tests stay offline: local bare repos and a local `packs.json`, never github.com; no model call.

## engine · Campaign gate · approved
The coordinator's brief (passing on the maintainer's "Yes, start E21") says to dry-run, then
build the children in order as draft PRs, each reviewed by the code reviewer. Recorded as
approved on that basis; per-child Spec and Plan gates are logged here rather than stopped on.
Merging stays with the maintainer.

Delivery note: as in E27 and E28, each PR opens as a draft against `main`; PR N carries N-1's
commits until N-1 merges. Merge in order, merging `main` into the next branch first.

## engine · gh:186 · Spec and Plan (logged under the Campaign gate)
- Spec: `evals.py check` takes a pack (its `evals/cases/`), a cases folder or one case file. A
  folder grades every case whose ticket has a run, prints `SKIP` for the rest, and fails on any
  failed or broken case or when nothing was graded. One case file behaves as before.
  `evals.py triggers --pack <dir>` adds the pack's skills and `evals/triggers.toml`, enabled or
  not. `examples/pack-acme` ships `evals/cases/acme-001.toml` (a run on `jira:ACME-1`) and two
  trigger cases.
- Plan: `scripts/evals.py`, `tests/test_evals.py` (`PackCasesTest` grades the acme case against a
  fake run folder), `docs/evals.md`, `docs/packs.md` layout, acme README.

## engine · gh:186 · review
Code review: 1 HIGH (test files written without UTF-8, breaking Windows), 2 MEDIUM (a check
error after the run was found counted as SKIP; no test for it), 3 LOW (a pack without
`evals/cases/` globbed its root; bad regex or JSON aborted a folder; `--pack` wording). All fixed.

## engine · gh:186 · verified
Draft PR #401 (base `main`). `validate` and the full suite passed before the push.

## engine · gh:187 · Spec and Plan (logged under the Campaign gate)
- Spec: `brainrc search [WORD...]` and `brainrc add <name|id>` read `packs.json` (schema
  `docs/schemas/packs.json.schema.json`) from `--index`, `BRAINRC_INDEX`, or brainrc/index. An
  entry names `git`, `tag`, optional `subdir`, `commit` and `requires_api`; unknown keys are
  ignored so #319's `tier` won't break older cores. `add` checks the pack API, fetches the tag
  into `$BRAINRC_HOME/index/staging/<name>` (50 commits deep), refuses a tag that moved off the
  indexed `commit`, validates the pack as `validate --pack` does without its validator or tests
  (it isn't trusted yet), and for an installed pack prints `update`'s commits and files and asks.
  Then it moves the clone into `packs/<name>`, writes `[name] git/ref/subdir` to
  `packs.local.toml` and applies with the pack marked moved, so the lock records the new commit.
  A refused or failed apply restores `packs.local.toml` and the old clone.
- Decisions: `add` refuses a name set up from a `path` or another URL; the index itself is
  fetched at its default branch, not pinned (its entries pin tags and commits).
- Plan: `brainrc/index.py` (new), `cli.py` (`search`, `add`, `cmd_add`), schema, docs
  (`docs/packs/pack-index.md`, commands, schemas, use-a-pack, mkdocs nav), `tests/test_index.py`.

## review · gh:187 · changes requested, then fixed
brainrc-code-reviewer: CRITICAL undo ran after apply had written (links, lock); HIGH local edits
in the clone were deleted; MEDIUM install and undo weren't safe against a failed rename; LOW a
disabled pack wasn't re-enabled, the validator wording, TOML-unsafe characters, a branch accepted
as a tag, the id unchecked, the schema's doc link. All fixed with tests (apply reports whether it
started writing; add undoes only before that).

## engine · gh:187 · verified
Draft PR #402 (base `main`). `validate` and the full suite passed before each push.

## engine · gh:319 · Spec and Plan (logged under the Campaign gate)
- Spec: entries gain `tier` (official, verified, community; default community), `signer`
  (verified: its repo's signing workflow, no ref) and `bundle` (a Sigstore bundle's path in the
  index repo). The index can't list an official id under another tier or call a non-official pack
  official. What is signed is `brainrc-pack v1 / pack / commit / tree` from the staged clone.
  `add` runs `cosign verify-blob --bundle --certificate-identity <workflow>@refs/tags/<tag>
  --certificate-oidc-issuer https://token.actions.githubusercontent.com`; with no cosign it
  refuses unless `--no-verify`; a community pack gets a warning.
- Decisions: cosign over `gh attestation verify` (no GitHub login or API call; one bundle per
  pack fits a multi-pack repo). Bundles live in the index repo, so `add` fetches nothing more.
  Official signer is fixed per repo: `https://github.com/brainrc/<repo>/.github/workflows/sign.yml`.
- Plan: `brainrc/signing.py` (new), `index.py`, `cli.py`, schema, docs, `tests/test_index.py`;
  brainrc/packs `.github/workflows/sign.yml` and its README.

## review · gh:319 · changes requested, then fixed
brainrc-code-reviewer: HIGH an official id could be added as community through the pack's own
`pack.toml`; HIGH cosign-installer isn't pinned to a commit; MEDIUM one bad tier broke the whole
index; `--no-verify` skipped a check that could run; missing tests. Fixed: `add` refuses an
official `pack.toml` id under another tier; a tier that doesn't fit makes only that entry
unaddable; `--no-verify` applies only with no cosign or no bundle; signed tiers need an `id`;
tags are limited to `[A-Za-z0-9._+/-]`; a pack folder that is a link in git has no tree. The
installer pin is left for the owner (its commit is in a repo this run can't read).

## engine · gh:319 · verified
Draft PR #403 (base `main`) and brainrc/packs#2 (the signing workflow).

## engine · gh:320, gh:321 · blocked
Both change brainrc/index, which this run can't reach; its first scaffold commit needs the
owner's yes.
