# Spec: pack-builder, generate the pack

Ticket: gh:169 · Size: standard · Status: delivered (campaign gh:122): brainrc/packs#5, merged and released in brainrc/packs v0.2.2

## Problem
#168's skill stops at an approved plan. Turning the plan into files still means knowing which
brainrc commands write what, how facts are dated, how guard rules are tested and when the pack is
done.

## Acceptance criteria
- **AC1**: After approval, the skill follows `references/generate.md`: `brainrc new pack`,
  `brainrc import`, `brainrc new skill` and `brainrc new rule`, then facts with `verified:` and
  `owner:`, `[[claims]]`, tripwires, guard rules with a test of each rule and its near miss, the
  connector, scope and gates.
- **AC2**: It repeats `brainrc validate --pack <folder>` until it exits 0 with no `WARN` and no
  `ERROR`, fixing the pack and never the check, and stops after three failed fixes of one error.
- **AC3**: It writes only inside the new pack's folder: no `--enable`, no `packs.local.toml`, no
  `apply`, and every `new` or `import` command names the folder.
- **AC4**: From #168's approved acme-web plan, following the skill gives a pack that validates
  with no warnings beside Gatework.

## Decisions
- `brainrc import` refuses a folder with files, so the skill imports into `<folder>/.import` and
  moves what it keeps. The provenance comment is shortened to the file's place in its repository,
  so the pack doesn't carry the layout of the machine it was built on.
- `new pack` pins `requires_api = "^1"`; the skill raises it to the pack API its facts and claims
  need.
- A stack an official pack covers is enabled, not rebuilt: no skill for it.
- #169 has no brainrc/brainrc change of its own; its record ships with #170's core PR, under
  sequential delivery.
- From review: the plan records whether Gatework is on, off or not fetched yet. A plan isn't ready
  while Gatework is on but not fetched; with it off, `validate` warns that no enabled pack reads
  the connector, domain rows and gates, and generate keeps them and reports the warning.
