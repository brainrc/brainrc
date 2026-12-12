# Spec: pack-builder, interview and pack plan

Ticket: gh:168 · Size: standard · Status: delivered (campaign gh:122): brainrc/brainrc#406, released in v0.8.50, and brainrc/packs#4, both merged

## Problem
Building a pack means knowing brainrc's layout, naming rules, facts format, guard rules and
connectors. Most of what a pack needs is already in the engineer's instruction files; the rest is
a few questions. Nothing turns those into a plan they can check before files appear.

## Acceptance criteria
- **AC1**: An official pack `brainrc/pack-builder` (folder `pack-builder` of brainrc/packs) ships
  the skill `brainrc-pack-builder`, with a thin `SKILL.md` and its detail in `references/`.
  `brainrc/pack-builder` is in `OFFICIAL_PACK_IDS` and docs/packs.md's official table; it is not
  a default pack (`packs.toml` unchanged).
- **AC2**: The skill reads, read-only, the files core's importers read (CLAUDE.md, AGENTS.md,
  Cursor, Copilot, Windsurf, a Claude Code plugin) and the repository's shape, then asks only what
  they left open: stack, ticket system, gates, risky commands, facts, scope.
- **AC3**: Its plan template has a section for identity (name, prefix, ID, checked by
  `brainrc new pack --dry-run`), sources, rules, domain rows, facts topics (dated, owned), tripwires,
  guard rules, connector, scope, gates, context cost and open questions; each is filled or
  `Not applicable:` with a reason.
- **AC4**: The skill stops for approval after showing the plan and writes nothing before it.
- **AC5**: Given `CLAUDE.sample.md` and `answers.toml`, following the skill gives a plan with
  every section filled or not applicable (`example-plan.md`).
- **AC6**: The pack validates with no warnings beside Gatework (`requires_api = "^1.2"`), and its
  tests check the README's token cost, the permission manifest, its trigger cases and AC3-AC4.

## Decisions
- Placement (brief): core ships no skills, so the issue's `skills/pack-builder/` path becomes a
  pack. Its name keeps the E29 `brainrc-` prefix for official items.
- `requires_api = "^1.2"`: the plans it writes use dated facts (1.1) and audit claims (1.2).
- The name check reuses `brainrc new pack --dry-run`, which checks the naming rules and writes
  nothing, so the skill never repeats the rules' logic.
- A tripwire keeps the command's old name out of the pack.
- brainrc/packs' CI pins validate-pack@v0.8.32, which refuses an unknown `brainrc/` ID. Its PR moves
  the pin to the release this PR makes; until then the new folder fails there.
