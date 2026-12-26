---
bump: patch
---
- `ruff format` now sets the layout of the code and the tests, and Ruff and Pyright check `tests/` too (Pyright from `tests/pyrightconfig.json`, which doesn't count a value that may be None in a test, since the test then fails anyway). Pyright also fails on a `# pyright: ignore` that is no longer needed, and the PR files check reads a skip's call whole, even when the formatter wrapped it over several lines, and counts only a reason passed as the reason argument (#427).
