---
bump: patch
---
- Pins Gatework v0.9.4. Gatework 0.9.2 records an approved gate's shell steps with
  `brainrc gate approve`, so the guard asks once for them; 0.9.3 declares `requires_api = "^1"`; 0.9.4
  adds `brainrc-correct`, which turns a correction into a check, a rule line or a skill edit,
  proposed as a draft for approval (#432).
- `docs/gatework.md` says what `brainrc-correct` does, crediting Cursor's pstack (MIT) (#432).
