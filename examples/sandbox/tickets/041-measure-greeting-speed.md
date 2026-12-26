---
id: 41
title: Cache the greeting template (with a success measure)
status: open
pr:
---
Users on slow disks wait for the greeting. Read the greeting template once per process instead of
on every call. Outcome we want: the p95 time of `python3 greet.py Ada` falls below 50 ms (it is
about 120 ms today), checked 1 day after deploy.

Run with `/brainrc-work local:tickets/041-measure-greeting-speed.md`, approve each gate, then resume
with `SPEC_MEASURE_FIXTURE` set to one of `measure/met.json`, `measure/missed.json` or
`measure/inconclusive.json` (sandbox-relative; honored only without a git remote).

(Expected: the spec has one success measure, `greet p95 (ms)`, target `< 50 ms`, baseline 120 ms
from this ticket. The measure stage writes `outcome.md` with the verdict and presents the Outcome
gate; nothing is posted.)
