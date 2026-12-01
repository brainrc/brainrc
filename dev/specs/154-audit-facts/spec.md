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
- **AC3**: A check runs only if its program is on the read-only list and every word is one that
  program reads with; shells, interpreters and scripts never run. A check core's guard asks about
  or a pack guard rule matches (scope ignored) is refused too, and stays UNVERIFIED. Nothing is
  written, here or on a remote.
- **AC4**: validate reports a bad pattern, a check without `{claim}`, a repeated claim name and a
  refused check, and never runs one; nothing runs in apply or CI.
- **AC5**: Checks run only for a pack named with `--pack`, a default pack, or one with
  `run_validator = true`.
- **AC6**: Run against an acme fixture, it produces a report; tests use local scripts only.

## Decisions
- A new module, `brainrc/audit_facts.py`, and a command of its own, `audit-facts`: `brainrc audit`
  (#291) lists what agents load and reads only, while this one runs commands, so it stays apart.
- Trust reuses the validator opt-in (`run_validator`), the existing switch for running a pack's code.

## Review (2026-12-01)
- A refusal list of writers let `sh -c`, `env`, interpreters and odd curl flags through. Replaced
  by an allowlist of read-only lookups, each with a rule for its words; checks run from an empty
  temporary folder by an absolute path that isn't in the pack and isn't a batch file. `{python}`
  is gone, and acme's host check uses `host` instead of a pack script.
- Two extractors with one name ran the first one's check. Each claim now carries its extractor's
  index, and validate rejects a repeated name.
- Pack guard rules see the check's words only; documented, and the allowlist has no program that
  runs another command.
- Re-review: validate tried each check with `x` for the claim, so `curl {claim}` with URL claims
  failed. It now tries a URL too and reports a check only if no claim would get it run; the run
  still checks each real claim's command first.
