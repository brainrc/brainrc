# Campaign gh:122 · pack-builder skill (E14)

## 2026-12-01T05:08:08Z · engine · Campaign gate · dry run
`/brainrc-work --campaign gh:122 --shape ordered --dry-run`, worked by hand: the skill ships in
brainrc/gatework, which isn't installed in the build environment.

- Members, all open on GitHub at the start: #168 (interview and pack plan), #169 (generate the
  pack), #170 (the eval case). No dependency links (`dependency_source: none`), so each
  `depends_on` is empty: Gatework records only links its `dependencies` connector returns. The
  order is the epic's build order, and each child builds on the one before.
- Shape: `ordered`, as the epic body names. Delivery: `sequential`, as the epic body names: one
  branch, `claude/project-thread-f9xi42`, in brainrc/brainrc and in brainrc/packs; each child's
  PRs open once the one before has merged, and the branch restarts from `main`.
- Precondition from the brief: E13's #404 and #405 merged and released (v0.8.48, v0.8.49), so
  facts and `[[claims]]` are in pack API 1.2 on `main` (e86e254).
- Placement: core ships no skills (AGENTS.md), so the skill is the new official pack
  `brainrc/pack-builder` in brainrc/packs, skill `brainrc-pack-builder`, not a default pack. The
  issues' `skills/pack-builder/` path predates that. Core gets the official ID and its row in
  docs/packs.md; brainrc/packs moves its validate-pack pin to the release that lists the ID.

## engine · Campaign gate · approved from the brief
Recorded from the coordinator's brief, not from a plan the maintainer saw: their message "Start
E14" (04:54:21Z) came before this dry run, which was written up at 05:08Z. The children's Spec and
Plan gates are not approved: each child's spec and verify go to the maintainer in its draft PR,
and merging is their approval. Merging, tagging, releasing and closing issues stay with them.

## engine · gh:168 · built
The pack `brainrc/pack-builder` in brainrc/packs: the skill reads the instruction files core's
importers read, interviews, writes a plan from a template with every section filled or not
applicable, checks the name with `brainrc new pack --dry-run`, and stops for approval. See
`dev/specs/168-pack-builder-plan/`.

## 2026-12-01T05:08:57Z · engine · gh:168 · delivered
Draft PRs brainrc/brainrc#406 (the official ID) and brainrc/packs#4 (the pack). They opened while
#169 and #170 were still being built locally, so review could start; the next child's PRs open
once these merge.

## engine · gh:169 · built
`references/generate.md`: from the approved plan, `brainrc new pack`, `import` into `.import`,
rules, domain skills, facts, tripwires, guard rules with tests, gates, then `validate --pack` until
clean. Followed by hand on the acme-web plan, it gave a pack that validates with no warnings. See
`dev/specs/169-pack-builder-generate/`.

## 2026-12-02T01:39:40Z · engine · gh:168 · merged
The maintainer merged brainrc/brainrc#406 (released in v0.8.50) and said yes to brainrc/packs#4,
which merged once its CI pinned v0.8.50. #168 closed with a note naming both.

## 2026-12-02T01:41:00Z · engine · gh:169 · delivered
Draft PR brainrc/packs#5, restarted from `main`. Review asked for the plan to record Gatework's
state, for the approval stop to say what approving writes, and for every command in a bash block;
fixed, and the re-review was clean.

## 2026-12-12T02:18:12Z · engine · gh:169 · merged
Merged on the maintainer's word, released in brainrc/packs v0.2.2. #169 closed with a note.

## engine · gh:170 · built
`evals.py check` grades a folder a run wrote (`run_dir`) with a `pack` check, on a fixed day
(`as_of`). The pack ships `pack-builder-001`, the recorded acme-web pack. See
`dev/specs/170-pack-builder-eval/`.

## 2026-12-12T02:24:37Z · engine · gh:170 · delivered
Draft PRs brainrc/brainrc#439 (`evals.py`'s `run_dir`, `as_of` and `pack` check) and
brainrc/packs#7 (the pack-builder eval case), both restarted from `main`. The recorded run took the
plan template's later lines and the guard test template's cleanup from #169's review.

## 2026-12-12T02:59:24Z · engine · Campaign gate · not approved
Review pointed out that the gate read approved though the maintainer never saw the plan: "Start
E14" came before the dry run. `approved_at` is now null. The plan to show them is the dry run
above: three children in order (#168, #169, #170), delivered one after another on one branch, as
the new official pack `brainrc/pack-builder` in brainrc/packs. #168 and #169 merged on their word,
PR by PR.
