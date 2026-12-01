---
bump: patch
---
- **[pack contract]** Facts, built in (#153): a pack's facts skill keeps a thin `SKILL.md` and one
  reference per topic, each with `verified: YYYY-MM-DD` and `owner:` frontmatter. `validate` warns,
  never fails, when a dated fact is older than the pack's new `max_fact_age_days` (default 90); a
  `verified` that isn't a date fails. Pack API 1.1 adds both, so `^1` pins keep working.
  `brainrc new pack` writes the dated layout, and `examples/pack-acme` has an `acme-facts` skill.
