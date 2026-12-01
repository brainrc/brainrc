# Verify: gh:154

| AC | Evidence |
|---|---|
| AC1 | docs/schemas/pack.toml.schema.json, docs/schemas/pack-api/1.2.json; tests/test_pack_api.py |
| AC2 | tests/test_audit_facts.py `ReportTest` |
| AC3 | tests/test_audit_facts.py `RefusalTest` (the review's cases and near misses), `SafetyTest` |
| AC4 | tests/test_audit_facts.py `ValidateTest` |
| AC5 | `test_an_untrusted_enabled_pack_runs_nothing` |
| AC6 | `test_the_acme_fixture_gets_a_report` |
