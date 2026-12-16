---
bump: patch
---
- An MCP call whose text is a commit trailer with one address (`Co-Authored-By: x <address>`,
  `Signed-off-by:`, any `…-by:` line) no longer counts as reaching a person. A mail header line
  (`Bcc: Eve <address>`), an address group, or any value under a key that names people still
  counts (#449).
