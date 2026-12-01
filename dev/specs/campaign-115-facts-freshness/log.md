# Campaign gh:115 · facts and freshness (E13)

## 2026-11-30T14:15:00Z · engine · Campaign gate · dry run
`/brainrc-work --campaign gh:115 --shape ordered --dry-run`, worked by hand: the skill ships in
brainrc/gatework, which isn't installed in the build environment.

- Members, both open on GitHub at the start: #153 (the facts pattern), then #154 (`brainrc
  audit-facts`). No dependency links (`dependency_source: none`); the order is the epic's, and
  the epic says the audit reads the `verified` dates #153 adds.
- Shape: `ordered`, as the epic body names. No other campaign or PR was open on `main` (6c7fea3,
  v0.8.47).
- Delivery: stacked branches, each draft PR against `main` (`claude/project-thread-jkf2nq` for
  #153, `-154` for #154), merged in order with `main` merged into #154's branch first.

## engine · Campaign gate · approved
The coordinator's brief passes on the maintainer's decision, "Run E13 first", with the plan:
#153 then #154, draft PRs only. Recorded as approved on that basis, and the children's Spec and
Plan gates with it. Merging, tagging, releasing and closing issues stay with the maintainer.

## engine · gh:153 · built
Facts references (`skills/*/references/*.md` with `verified:` and `owner:`), `max_fact_age_days`
(default 90) and the stale-fact warning in `brainrc/facts.py`, pack API 1.1. See
`dev/specs/153-facts-pattern/`.

## engine · gh:153 · delivered
Draft PR #404 on `claude/project-thread-jkf2nq`.

## engine · gh:154 · built
`brainrc audit-facts` in `brainrc/audit_facts.py`, `[[claims]]` in pack.toml, pack API 1.2. See
`dev/specs/154-audit-facts/`. Its branch, `-154`, starts from #153's; merge #153 first, then
merge `main` into `-154`.

## review · gh:153
- 2026-12-01: review of #404 found `test_template_is_valid_without_warnings` ran on the real clock, so
  it would fail from 2027-03-01. It now pins the clock to the template's `verified` date. The whole
  suite passes with validate's clock set a year on.

## review · gh:154
- 2026-12-01: checks are now an allowlist of read-only lookups run from an empty folder (the
  refusal list let shells and interpreters write); claim names must be unique and each claim keeps
  its extractor; pack API 1.2 re-frozen (unreleased).
- 2026-12-01: re-review of #405: validate refused `curl {claim}` and `wget --spider {claim}` when
  the claim is the URL; it now also tries a URL-shaped stand-in. The run stays strict.
