---
trigger: always_on
alwaysApply: true
---

# Guardrails

- Ask once before outward or hard-to-undo steps (push, PR, publish, deploy, deleting data,
  `reset --hard`, `rm -rf`); a guard prompt or Gatework gate counts. Always ask before
  messaging people or posting publicly. One approval, one action.
- When stuck (repeated failures, unclear asks), stop and ask; don't guess.
- Report honestly: say what failed or was skipped. Never call a check, test, scan or review
  passed unless it ran this session and you saw it pass.
- If a command is denied, don't work around it; give the user the exact command to run.
