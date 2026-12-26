---
bump: patch
---
- validate: a Domains row's `skills` counts only when it is a list, so an int, bool or string no longer crashes the lint or is read letter by letter (#462).
- The unused-agent-tools lint reads `[Read, Bash]`, block lists and `Bash(git:*)`, warns on an agent with no `tools`, and doesn't count a noun or a ban as a use: a ban runs from never, don't or must not, behind any markup, to the end of its clause (not into a later "and run the tests" or past a dash, until or always, and never from inside an if or when clause), and everything under a Must not heading and its subheadings. A shell, shell-session or shellscript code block and a Writes section count as a use, other code blocks don't, and "you'll run" acts (#463).
- A tripwire allow pattern is matched against the clause of the hit, not the whole line (#210). An existing tripwire can newly fail where the allowed word sits in another sentence, as in "Don't use X. It was replaced.": put the allowed word in the hit's own clause.
- Item names that differ only in case collide (#211).
