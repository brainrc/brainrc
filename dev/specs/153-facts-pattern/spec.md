# Spec: the facts pattern, built in

Ticket: gh:153 · Size: standard · Status: approved (campaign gh:115)

## Problem
Packs keep facts (repositories, hosts, tools, teams) in a skill, but nothing says when one was
last checked or by whom, so a stale fact looks as good as a fresh one.

## Acceptance criteria
- **AC1**: docs/packs.md § Facts documents the pattern: a thin SKILL.md, one reference per topic,
  "facts beat memory", and the `verified:`/`owner:` frontmatter.
- **AC2**: `max_fact_age_days` in pack.toml (integer, at least 1, default 90, in the schema and
  the docs). A wrong type fails like any schema error.
- **AC3**: Given a reference under `skills/*/references/` with `verified` older than the limit,
  validate warns, naming the file, the age, the limit and the owner; it never fails for it. A
  `verified` that isn't YYYY-MM-DD fails.
- **AC4**: examples/pack-acme has a dated `acme-facts` skill and a 30-day limit; with the clock
  fixed, 30 days on it is clean and 31 days on it warns.
- **AC5**: `brainrc new pack` writes the facts skill in this layout, dated today and owned.
- **AC6**: A pack with no dated facts validates exactly as before; pack API 1.1 is frozen and the
  contract test passes, so `^1` pins keep working.

## Decisions
- Only files under a skill's `references/` count, never SKILL.md, whose frontmatter is the
  harnesses' format. A file without `verified` isn't a dated fact and isn't checked.
- `owner` is optional; the warning names it when there is one.
- A `verified` more than a day in the future warns (a day's grace for time zones east of UTC).
