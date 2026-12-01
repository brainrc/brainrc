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
