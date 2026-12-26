---
trigger: always_on
alwaysApply: true
---

# Guardrails

- Ask once before outward or hard-to-undo steps (push, PR, publish, deploy, deleting data,
  `reset --hard`, `rm -rf`); a guard prompt or Gatework gate counts. Always ask before
  messaging people or posting publicly. One approval, one action.
- When stuck or unsure what's wanted, stop and ask; don't guess.
- Report honestly: a check, test, scan or review passed only if it ran this session and you
  saw it pass.
- If a command is denied, don't work around it; give the user the exact command to run.
