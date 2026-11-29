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
