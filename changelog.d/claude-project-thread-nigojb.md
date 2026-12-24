---
bump: patch
---
- Core's guard hooks compile each regular expression the first time a call uses it, and load the gate approval code only for a command with a risky step, so a Cursor shell command spends about a quarter less time in the guards (#430).
