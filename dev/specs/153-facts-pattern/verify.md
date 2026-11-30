# Verify: gh:153

| AC | Evidence |
|---|---|
| AC1 | docs/packs.md § Facts; employer-pack.md steps 2 and 4 |
| AC2 | docs/schemas/pack.toml.schema.json; tests/test_facts.py `test_max_fact_age_days_is_a_whole_number_of_at_least_1`, `test_the_default_limit_is_90_days`, `test_the_pack_sets_its_own_limit` |
| AC3 | tests/test_facts.py `FreshnessTest` |
| AC4 | tests/test_facts.py `ExampleTest`; tests/test_brainrc.py `test_example_pack_is_valid_without_warnings` (clock on the verified day) |
| AC5 | tests/test_facts.py `NewPackTest`; tests/test_new_pack.py `test_the_layout`; scripts/pack_template.py (examples/pack-template) |
| AC6 | tests/test_facts.py `test_a_pack_with_no_facts_validates_as_before`; tests/test_pack_api.py |

Commands: `python3 scripts/brainrc.py validate`, `python3 -m unittest discover -s tests`,
`python3 scripts/check_tutorial.py`, `python3 scripts/pack_template.py`, `python3 scripts/pack_reference.py`.
