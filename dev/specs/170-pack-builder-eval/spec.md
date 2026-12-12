# Spec: pack-builder, eval case

Ticket: gh:170 · Size: standard · Status: presented in draft PRs (campaign gh:122); not yet approved

## Problem
Only an eval shows the skill still produces a working pack. `evals.py check` grades Gatework runs
by their ticket; the pack-builder's run is a folder of files, and the facts it dates go stale in
90 days, after which a recorded run would warn.

## Acceptance criteria
- **AC1**: A case can name the folder a run wrote, `run_dir` (relative to the project, never
  outside it), instead of `ticket_ref`, and not both; in a folder of cases a missing `run_dir` is
  skipped.
- **AC2**: A `pack` check passes when `brainrc validate --pack` passes on the pack (at `path`, never
  outside the project) with no `WARN`
  (unless `warnings = true`) and it has at least `domains` domain rows, `tripwires` tripwires and,
  with `facts = true`, a facts skill with a dated reference. `fetch_defaults = true` checks it
  beside the default packs.
- **AC3**: `as_of = YYYY-MM-DD` grades on that day's clock, so a recorded run's facts don't go
  stale in CI; any other `as_of` is an error that names it.
- **AC4**: brainrc/packs `pack-builder` ships the case `pack-builder-001` (sample CLAUDE.md and
  scripted answers in, the acme-web pack out, recorded by following the skill's steps by hand)
  with one domain row, a facts skill and two tripwires, and its tests run `evals.py check` on it,
  with no model.
- **AC5**: docs/evals.md documents `run_dir`, `as_of`, the `pack` kind and the case.

## Decisions
- The recorded run is graded, not regenerated: nothing in CI calls a model.
- `as_of` patches `brainrc.facts.today` in the `validate` child process, the one clock the facts
  check reads; the rest of validate runs as it does for anyone.
