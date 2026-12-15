---
bump: patch
---
- On a tool not named for a database, `DELETE payroll p` and `DELETE payroll a` (Oracle's DELETE with
  no FROM, and a table alias) now ask instead of passing as English. A DELETE reads as English only by
  a word like the or a outside a name or alias slot, so "Delete old branches" asks there too (#448).
