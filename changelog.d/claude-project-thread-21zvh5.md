---
bump: patch
---
- Every harness's adapter runs core's guards in its own process (#430): `guard_bridge` imports each
  guard and calls its `evaluate` instead of starting a Python per guard, so a shell command in Cursor
  starts one interpreter, not three, and takes about half as long (still just over the 50 ms bar
  on GitHub's runners). Decisions are unchanged.
  `docs/hook-latency.md` has the numbers.
