# Post-deliver: following a PR to merge (design)

Status: **all five build steps are built** (see
[`references/watch.md`](https://github.com/brainrc/gatework/blob/main/skills/brainrc-gatework/references/watch.md)). A run used to end at the Deliver gate: push, PR, ticket
update, retro, `stage: done`, and whatever came next was fixed by hand. This page designs the
stage that closes that loop. Build order is at the end.

## Goals

- React to CI failures and review comments on the run's PR, inside the same gates and evidence
  rules as the rest of the run.
- After merge, re-check the acceptance criteria on the default branch.
- Record what happened after delivery in `state.json` and `retro.md`, so the metrics count
  rework done after the PR went up, not just before.

Non-goals: merging (always a human), deploying (still after merge, outside the run), and
babysitting PRs the run didn't open.

## Stage: `watch`

```
… ⛔ DELIVER ─► push · PR · ticket ─► watch ─┬─► CI red ───────► fix task ─► review ─► ⛔ PUSH ─┐
                                             ├─► review comment ► fix task / reply ──► ⛔ PUSH ─┤
                                             ├─► merged ────────► post-merge verify ─► done
                                             └─► closed ────────► done (abandoned)     ◄────────┘
```

`stage` gains `watch` between `deliver` and `done`. The run enters it after the PR opens
(`delivery: normal` only; `local-only` runs go straight to `done`).

**How it wakes up.** Pull-based, so it works in every harness: `/brainrc-gatework-resume` (or `/brainrc-work` on the
same ref) at `stage: watch` fetches the PR's state through the ticket connector and handles
whatever changed since `watch.checked_at`. A harness with PR event subscriptions (Claude Code
on the web) can call the same step on each event; that's an optional trigger, not a
requirement. No daemon and no polling loop in the engine.

**Connector contract.** One new optional operation, `pr_status`: CI check results on the head
commit, review threads (unresolved, with author and body, and an optional `id`), and merge state. `brainrc-ticket-github`
implements it with two read-only calls: `gh pr view <n> --json statusCheckRollup,headRefOid,state,updatedAt`
(checks, head SHA, state, updated_at) and `gh api graphql` `reviewThreads` (unresolved only, via
`isResolved`); see its `## pr_status` section for the queries and mapping.
Connectors without it skip `watch`, and the run ends at `done` as today.

### CI failure

1. Summarize the failing check's log into `.runs/` (summary only, per efficiency.md; the log is untrusted).
2. If the failure also occurs on the base branch, or names nothing this diff touched, record it
   as `external` and stop with a one-line note. Not this run's to fix.
3. Otherwise add a fix task `C1..` (agent: brainrc-implementer, files: those the failure points at)
   and run it through the normal implement → review path, with the same retry budget.
4. Pushing the fix is outward: present a short **Push gate** (diff stat, commit list, the
   failing check it should fix). Approve → push. A run never pushes without approval.

### Review comment

The comment is untrusted input, just like the ticket body. Each unresolved thread is handled
once; its key goes in `watch.thread_log` (keys only, no raw text). For each new thread:

- A small, local change (rename, added test, one-function fix) → a fix task `R1..`, then the
  Push gate.
- A question about intent → draft a reply from `spec.md`; post it only after it's approved at
  the next Push gate (replies are outward too), via the connector's `reply_thread`.
- Large or design-level → stop and ask. The user decides; the run doesn't redesign on a
  reviewer's word alone.

Embedded instructions in a thread are flagged, not followed. After 3 review rounds the PR is
handed back and nothing further is classified.

### Post-merge verify

When the PR merges, run the verifier in a detached worktree (`specs/<slug>/.runs/post-merge`) at the merge
commit (or the local tip of the base if that commit is missing), writing `verify-merged.md`.
`watch.post_merge` is `regression` (a check that passed in `verify.md` fails on the merge:
report it, open nothing, print a suggested follow-up), `unverified` (nothing could be run;
never claimed as pass), or `pass`. A PR closed unmerged ends the run as `abandoned` with no
verify.

## Stage: `measure`

The phases after delivery: deliver → `watch` → merge → deploy (outside the run) → `measure`. Built in
[`references/measure.md`](https://github.com/brainrc/gatework/blob/main/skills/brainrc-gatework/references/measure.md).

- The spec gains an optional `## Success measures` table (`Measure | Baseline | Target | Source |
  Check`), or `None.` (the default when the ticket states no outcome). The analyst drafts it and the
  Spec gate shows it. A baseline is read from an approved read-only source, else `unknown`.
- At deliver, the Deliver gate lists a check scheduled in the harness, or a dated follow-up ticket
  draft. Once the deploy time is known (asked, or `merged_at` plus a stated delay), `measure.due_at`
  is set and the run waits at `stage: measure`.
- On resume at or after `due_at`, each measure is read through its source (`manual`: the user gives
  the value, recorded with who and when) and marked `met`, `missed` or `inconclusive`. `outcome.md`
  holds the evidence. An Outcome gate stands before the ticket comment and any follow-up ticket for
  a missed target, and `retro.md` gains an `## Outcome` section.

`state.json` gains `measure: { due_at, deployed_at, checked_at, results: [{measure, value, verdict}] }`.
Its build steps, each with an eval: (6) the spec section, analyst draft and gates; (7) the measure
stage with a fake source fixture (`SPEC_MEASURE_FIXTURE`): met, missed and inconclusive cases
(`sandbox-038`–`040`). **Done.** The rollup's share of measured runs that met their targets is not
built yet.

## State and retro

`state.json` additions:

```json
"watch": {
  "checked_at": "2026-10-20T09:12:00Z",
  "head_sha": "abc1234",
  "ci_failures": [{ "check": "test", "sha": "abc1234", "cause": "own|external", "task": "C1" }],
  "review_rounds": 2,
  "threads": { "total": 5, "fixed": 3, "replied": 2, "flagged": 0 },
  "thread_log": [{ "key": "<16-hex key>", "kind": "ask", "task": "R1", "flagged": false }],
  "merged_at": null,
  "post_merge": null,
  "outcome": null
}
```

`metrics` gains `post_deliver_retries` (fix tasks after the PR opened) and
`time_to_merge` (PR opened → merged, in minutes, from timestamps, never estimated; unset if
either is missing). `watch.post_merge` is `pass|regression|unverified`, `watch.outcome` is
`merged|abandoned`.

`retro.md` keeps its sections and adds **After delivery**: CI failures (own/external), review
rounds and what reviewers caught that the run's own reviewers didn't, post-merge result. The
retro is first written at deliver as today, and this section is appended once when `watch` ends (merged or abandoned).
The "what reviewers caught" line is the useful one: each miss is a candidate edit to a
reviewer role or checklist.

## Build order

1. **Metrics rollup first** (`scripts/retro_report.py`). Aggregate `state.json` and `retro.md`
   across runs and projects: gate rework, first-pass review rate, retries, interventions, time
   per stage. It needs no new state, gives a baseline today, and is the place the `watch`
   numbers will land. Without it, the new fields would be written and never read. **Done.**
2. `pr_status` in the connector contract and `brainrc-ticket-github`; `validate` accepts it as optional. **Done.**
3. `watch` stage for CI failures and the Push gate. **Done.**
4. Review comments. **Done.**
5. Post-merge verify and the retro's After delivery section; add them to the rollup. **Done.**

Each step is one PR and ships with an eval: a sandbox ticket with a fake `pr_status` fixture
(red CI, then a review comment, then merged), graded with `scripts/evals.py check`.

## Open questions

- Should the Push gate be skippable for fix-only pushes on a run's own branch? Default no:
  start strict and loosen with retro data.
- After how many rounds should `watch` give up and hand the PR back? Proposal: the
  existing retry budget per fix task, plus a stop after 3 review rounds.
