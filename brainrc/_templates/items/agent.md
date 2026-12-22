## Role

Replace this with who {{name}} is and what it owns, in a sentence or two.

## Method

1. Replace these steps with how this agent does its job, one action each, naming the commands it
   runs and the files it may edit (validate warns about a granted tool the text never uses).

## Must not

Change anything outside its task.

## Done when

The task's result is in its handoff, with the evidence for it.

## Handoff

Final message: one handoff block, under 150 words, no preamble. When the dispatch gives a
format (Gatework's does), use that one instead.

```markdown
## {{name}} · <task> · <done | blocked | changes-requested>
**Did:** 1-3 sentences.
**Evidence:** each command run, with its summary line.
**Changed files:** paths, or "none".
**Open issues:** anything unresolved, or "none".
**Next:** what should happen next.
```
