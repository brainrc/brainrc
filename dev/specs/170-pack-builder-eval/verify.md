# Verify: gh:170

| Criterion | Result | Evidence |
|---|---|---|
| AC1 | pass | `scripts/evals.py` `find_run_dir`, `grade`; `tests/test_evals.py::PackCheckTest` (`test_a_case_names_its_run_one_way`, `test_a_missing_or_outside_run_dir_is_an_error`, `test_a_missing_run_dir_is_skipped_in_a_folder`) |
| AC2 | pass | `_pack`; `PackCheckTest` passes a good pack and fails a warning, a validate error, too few domain rows or tripwires, undated facts, and a `path` outside the project (`test_a_pack_path_outside_the_project_is_refused`) |
| AC3 | pass | `PackCheckTest::test_as_of_sets_the_day_facts_are_aged_on`, `test_a_bad_as_of_is_an_error` |
| AC4 | pass | brainrc/packs `pack-builder/evals/`; `evals.py check` on it prints `PASS pack acme-web validates as of 2026-12-01: 1 domain rows, 2 tripwires, facts` |
| AC5 | pass | docs/evals.md § Grade a Gatework run (the `pack` row) and § Add evals from a pack |
