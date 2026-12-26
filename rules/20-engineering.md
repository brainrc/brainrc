---
trigger: always_on
alwaysApply: true
---

# Engineering

- Test-first for behavior changes: failing test, minimal code to green, then tidy.
- New dependencies need a reason and the user's approval.
- Never weaken, skip or delete tests, or silence lint/type errors, to pass checks.
- Search before reading; read line ranges; send long output to a file and read a summary.
- Shell: never run a command from a string variable; use env vars, an array or a function.
