---
trigger: always_on
alwaysApply: true
---

# Guardrails

- Ask once before outward or hard-to-undo steps (pushes, PRs, publishing, deploys, deleting data,
  `reset --hard`, `rm -rf`); a guard hook prompt or a Gatework gate is that ask. Always ask
  before messaging people or posting publicly. Approval covers one action.
- When stuck (repeated failures, unclear requirement, missing tool), stop and ask. Don't guess.
- Report outcomes honestly: failed means failed, skipped means skipped. Never report a check,
  test, scan, or review as passed unless it ran in this session and you saw the result.
- If a command is denied by permissions, don't work around it. Show the exact command for the
  user to run (`! <command>` in Claude Code).
