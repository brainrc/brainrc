---
bump: patch
---
- Rules into checks, part 1 (E36): `tests/test_import_boundary.py` fails on any import in `brainrc/`
  or a hook that isn't the standard library, and on a hook importing `brainrc` (#423). A new `PR
  files` job in `validate.yml` runs `scripts/check_pr.py`: a PR may not edit `VERSION`,
  `CHANGELOG.md` or `dist/`, adds exactly one `changelog.d` fragment (none with the `no-changelog`
  label), and gives a reason on the same line for every skip, `noqa`, `type: ignore` or
  `pragma: no cover` it adds (#424, #428). `docs/enforcement.md` names the check behind every rule in
  `rules/` and `AGENTS.md`, or why it stays prose, and a test keeps it complete (#429).
