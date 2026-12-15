---
bump: patch
---
- An MCP call whose text is a `Co-Authored-By: x <address>` trailer no longer counts as reaching a
  person: an unquoted name before an address has no colon. A quoted name, or any value under a key
  that names people, still counts (#449).
