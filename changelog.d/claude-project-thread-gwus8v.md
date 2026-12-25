---
bump: patch
---
- validate: a Domains row's `skills` counts only when it is a list, so an int, bool or string no longer crashes the lint or is read letter by letter (#462).
- The unused-agent-tools lint reads `[Read, Bash]`, block lists and `Bash(git:*)`, warns on an agent with no `tools`, and doesn't count a noun or a ban as a use; a shell code block and a Writes section do (#463).
- A tripwire allow pattern is matched against the clause of the hit, not the whole line (#210).
- Item names that differ only in case collide (#211).
