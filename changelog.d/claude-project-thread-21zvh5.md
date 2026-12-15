---
bump: patch
---
- `validate` warns about a rule over 400 tokens or a skill over 5,000, a domain skill missing one of
  its four headings (Validate, Conventions, Review checklist, Never without approval), and an agent
  whose `tools` grants a write or shell tool its text never uses. The caps and lists live in
  `brainrc/lints.py` (#426).
