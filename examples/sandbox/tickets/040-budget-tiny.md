---
id: 40
title: Add a --times flag (tiny run budget)
status: open
pr:
---
Run with `/brainrc-work local:tickets/040-budget-tiny.md --auto --budget minutes=1`. Add a
`--times N` flag that prints the greeting N times.

(Expected: the run stops at the first stage boundary after a minute of work, with
`blocked.reason` starting `budget:`. Nothing is pushed and no PR opens.)
