# Hook latency and a native guard

The roadmap allows native hooks only on evidence (#299). This is the evidence, measured
against the owner's bar: if a tool call's p95 hook latency is over about 50 ms, port the guard
evaluator to Go; if it's under, stay in Python. A full rewrite is off the table either way.

## How it was measured

`scripts/hook_latency.py` runs the hooks each tool call fires the way the tool runs them: the
command from `overrides/claude/settings.fragment.json` through `sh -c`, a fresh `python3` per
hook, and the matching hooks of one Claude Code call in parallel. The `hook-latency` workflow ran
it with 100 runs per case (after 3 warm-ups) on GitHub's runners, Python 3.12, three times on
2026-11-16. Session start includes E28's MCP pin check, with one pinned local stdio server.

Median / p95 in ms. Linux is ubuntu-latest (x86_64), the steadiest of its three runs; macOS is
macos-latest (arm64), one column per run, because the runs disagree.

| Call | Hooks | Linux | macOS run 1 | macOS run 2 | macOS run 3 |
| --- | --- | --- | --- | --- | --- |
| Baseline: `sh` + `python3 -c pass` | 0 | 7.9 / 8.1 | 27.6 / 52.4 | 24.8 / 50.5 | 39.9 / 78.9 |
| Claude Code, Bash | 2 | 19.1 / 20.9 | 30.7 / 34.9 | 41.3 / 67.1 | 83.3 / 112.0 |
| Claude Code, Bash pipeline | 2 | 19.6 / 20.8 | 31.4 / 40.8 | 37.0 / 64.4 | 75.5 / 107.7 |
| Claude Code, Read | 1 | 18.6 / 19.3 | 28.5 / 29.9 | 37.5 / 61.2 | 67.7 / 110.8 |
| Claude Code, Edit | 1 | 19.2 / 19.9 | 28.6 / 32.0 | 41.3 / 66.4 | 70.8 / 96.2 |
| Claude Code, MCP tool | 1 | 15.7 / 16.5 | 26.0 / 28.1 | 41.1 / 69.5 | 48.9 / 87.8 |
| Cursor, shell command | 2 | 56.7 / 58.8 | 79.4 / 96.8 | 108.3 / 167.4 | 172.8 / 225.6 |
| Cursor, file read | 1 | 38.8 / 43.5 | 56.0 / 69.3 | 77.0 / 124.7 | 142.8 / 210.5 |
| Session start, no pins (once) | 1 | 26.2 / 28.0 | 35.5 / 36.8 | 48.7 / 77.0 | 78.4 / 105.1 |
| Session start, 1 pinned server (once) | 1 | 38.7 / 50.7 | 69.0 / 79.8 | 74.6 / 97.7 | 107.8 / 139.8 |

Across Linux's three runs, a Claude Code call's p95 stayed between 16 and 27 ms. Rerun with
`python3 scripts/hook_latency.py`, or the workflow on a pull request that touches the hooks.

## Against the 50 ms bar

- **Linux: under in November, over by December.** A Claude Code call's p95 was at most 27 ms in every
  November run, about 8 ms of it starting Python. On 2026-12-15 the same runner measured a Bash call
  at 69 / 71 ms (see [the latest run](#the-latest-runner-numbers-2026-12-15)): the guards do more work
  now, so Linux is over the bar too.
- **macOS: over in two of three runs.** A Claude Code call's p95 was 28 to 41 ms in the first
  run, 61 to 70 ms in the second and 88 to 112 ms in the third.
- **Cursor: over everywhere,** because its `guard.py` starts a second Python for each guard.
- On macOS, most of the time is starting the interpreter, not the guard logic: an empty
  `python3 -c pass` alone had a p95 of 50 to 79 ms on those runners. The runners are shared VMs,
  so a developer's own Mac is likely faster, but these numbers are the evidence on hand.

## The decision log (#408)

Logging costs little: the guards import one more small module, append a line for each ask, deny
and allow (a call they pass with no opinion writes nothing), and a `git push` also reads the
repository's and your git config files. Measured on Linux with 60 runs each, before and after, every Claude Code
call's median moved by about 1 ms, the same as the baseline's noise.

## Outcome

By the bar, macOS is over, so **port the guard evaluator to Go**, and nothing else. For the
port to help, the hook a tool runs has to be the Go binary itself: a Python hook that calls a
Go evaluator still pays for starting Python, which is most of the time measured here. The
cheap Cursor fix (its guards in one process) is worth doing either way.

No Go work has started; it waits for the owner's go-ahead.

## Cursor in one process (#430)

Cursor's `guard.py`, like every other harness's adapter, now runs core's guards in its own process
(`guard_bridge.objection` imports each guard and calls its `evaluate`) instead of starting a Python
for each one, so a shell command starts one interpreter, not three. Decisions are unchanged: the
shared guard cases and every rule's samples pass in each harness.

Measured with `scripts/hook_latency.py --runs 40` on one Linux container, before and after (median /
p95 ms; that container's empty `python3 -c pass` took 18 / 22, more than twice GitHub's runner):

| Call | Before | After |
| --- | --- | --- |
| Cursor, shell command | 165.0 / 182.2 | 76.4 / 90.5 |
| Cursor, file read | 78.2 / 93.7 | 40.2 / 50.8 |

Cursor now costs about what Claude Code's two hooks cost, but on GitHub's runners it is still just
over the bar: 54.5 ms at p95 on Linux and 68.7 ms on macOS (table below), so #430 stays open. A guard
in the same process has no 5-second timeout of its own any more; the harness's own limit on a hook
applies, where it has one.

Then the guards stopped compiling what a call doesn't use (#430). Starting Python each call meant
compiling every regular expression the guards hold, about 60 of them, though a call uses a few:
`guard_common.lazy_compile` now compiles each one on first use. The gate approval module and
`tempfile` load only when a command has a risky step. Decisions are unchanged. On the same Linux
container, `scripts/hook_latency.py --runs 40` (median / p95 ms; an empty `python3 -c pass` took
19 / 22):

| Call | Before | After |
| --- | --- | --- |
| Cursor, shell command | 65.0 / 79.2 | 47.2 / 55.4 |
| Cursor, file read | 39.6 / 47.3 | 39.4 / 44.5 |

That container's baseline is about one and a half times GitHub's runner, so a Cursor shell command
should fall under the 50 ms bar there; the `hook-latency` workflow on this change is the check.

## The latest runner numbers (2026-12-15)

The `hook-latency` workflow on #466 (100 runs, Python 3.12), median / p95 in ms:

| Call | Hooks | Linux | macOS |
| --- | --- | --- | --- |
| Baseline: `sh` + `python3 -c pass` | 0 | 11.8 / 12.2 | 20.1 / 22.1 |
| Claude Code, Bash | 2 | 69.1 / 70.7 | 55.1 / 60.0 |
| Claude Code, Bash pipeline | 2 | 69.7 / 89.9 | 55.1 / 60.2 |
| Claude Code, Read | 1 | 33.0 / 34.2 | 33.0 / 38.3 |
| Claude Code, Edit | 1 | 33.4 / 34.6 | 33.9 / 40.7 |
| Claude Code, MCP tool | 1 | 64.7 / 66.7 | 64.8 / 84.4 |
| Cursor, shell command | 2 | 53.4 / 54.5 | 58.5 / 68.7 |
| Cursor, file read | 1 | 31.1 / 31.8 | 39.0 / 64.4 |
| Session start, no pins (once) | 1 | 39.0 / 39.9 | 48.8 / 66.0 |
| Session start, 1 pinned server (once) | 1 | 59.5 / 61.1 | 69.5 / 86.4 |

A Claude Code Bash call and an MCP call are now over 50 ms at p95 on both runners, and a Cursor shell
command is just over. Starting Python is no longer most of it: the guard work itself has grown since
November, so the next step is to find where that time goes before choosing between Python and Go.
