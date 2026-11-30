# Spec: brainrc audit-facts

Ticket: gh:154 · Size: standard · Status: approved (campaign gh:115)

## Problem
Fact rot is the main way packs go wrong, and most facts (repository names, hosts, IDs) can be
checked by a command. Nothing runs those checks.

## Acceptance criteria
- **AC1**: A pack declares `[[claims]]` in pack.toml: `name`, `pattern`, `check` (argv with
  `{claim}`), optional `paths`, `false_exit`, `false_output`, `timeout`. Pack API 1.2, frozen.
- **AC2**: `brainrc audit-facts` reads the dated facts (or `paths`), runs each check once per claim
  from the pack's root, never through a shell, and reports TRUE (exit 0), FALSE (an exit in
  `false_exit`, output matching `false_output` if set) and UNVERIFIED (anything else); `--json`,
  `--list`; exit 1 when a claim is FALSE.
- **AC3**: A check core's guard asks about, a pack guard rule matches (scope ignored), or a file
  writer is refused and stays UNVERIFIED. Nothing is written to a remote.
- **AC4**: validate reports a bad pattern, a check without `{claim}` and a refused check, and never
  runs one; nothing runs in apply or CI.
- **AC5**: Checks run only for a pack named with `--pack`, a default pack, or one with
  `run_validator = true`.
- **AC6**: Run against an acme fixture, it produces a report; tests use local scripts only.

## Decisions
- A new module, `brainrc/audit_facts.py`, and a command of its own, `audit-facts`: `brainrc audit`
  (#291) lists what agents load and reads only, while this one runs commands, so it stays apart.
- Trust reuses the validator opt-in (`run_validator`), the existing switch for running a pack's code.
