# Campaign gh:407 log

This record was written after the fact, at review, from git, GitHub and the run's own messages.
Every time below comes from one of those; none is estimated.

## 2026-12-12T01:54:22Z · intake
- Members gh:408 to gh:415, in the brief's order. Shape `ordered`, delivery sequential on the one
  branch this run may push to, a draft PR per two to four members.
- Not run through Gatework's gates: there is no spec folder per member and no gate was presented
  or approved, so `gates` is empty and no gate time is recorded. The brief itself was the order.

## 2026-12-12T02:13:40Z · gh:408 and gh:409 committed
Both commits carry this time: they were made in one shell step, within the same second, after the
work, not rewritten later. Each member has its own commit.

## 2026-12-12T02:28:30Z · gh:410 and gh:411 committed
The same: one shell step, one commit each.

## 2026-12-12T02:28:54Z · draft PR #440 opened
gh:408 to gh:411 in one draft PR.

## 2026-12-12T02:44:58Z · CI finished at f6ecdab
Every check passed or was skipped.

## 2026-12-12T02:54:38Z · review back
Seven problems, six nits and this missing record. Fixed on the same branch before gh:412 goes
further; gh:412 and gh:413 wait locally until #440 lands.

## 2026-12-12T05:04:35Z · CI finished at 7c57609, the review fixes
19 checks passed and 2 were skipped.

## 2026-12-12T05:14:35Z · re-review back
Both blockers closed; two new gaps (`gh pr --repo x merge`, MCP reply, forward, comment, invite
and share tools) and four nits, fixed on the same branch.

## 2026-12-12T16:08:43Z · CI finished at 9c2193e, the re-review fixes
19 checks passed and 2 were skipped.

## 2026-12-12T18:42:17Z · third review back
Every earlier fix held. Two gaps (MCP review, message and invite tools under a server allow;
code-running options after a target runner) and one nit (a read word hid a later step), fixed on
the same branch.

## 2026-12-12T19:34:35Z · CI finished at dd7185f, the third review's fixes
19 checks passed and 2 were skipped.

## 2026-12-12T19:57:53Z · fourth review back
Every earlier fix held. Three gaps (Google Calendar guest fields and update mail, package runners
like `npx` and `go run`, write tools under a whole-server MCP allow) and two nits, fixed on the
same branch.

## 2026-12-12T20:50:19Z · CI finished at d0ab6fe, the fourth review's fixes
19 checks passed and 2 were skipped.

## 2026-12-12T21:00:12Z · fifth review back
Every earlier fix held. Three gaps (a glob in the slot that names what `uv run`, `go run`, `bun`
or `npm create` runs; write words after a read word under a whole-server MCP allow, and `query`
with write SQL; attendee fields other than Google Calendar's, nested ones, and booking tools) and
two nits, fixed on the same branch by class: the run slot, change words anywhere in a read name,
people keys anywhere in any call's input.

## 2026-12-12T23:58:41Z · CI finished at 33931ff, the fifth review's fixes
19 checks passed and 2 were skipped.

## 2026-12-13T02:42:24Z · sixth review back
Every fifth-round case held. Five gaps (options with a value before a runner's subcommand or run
slot, other run-anything programs and installs, SQL writes the pattern missed, more people fields,
more change words and POST under a whole-server MCP allow) and two nits, fixed on the same branch
by turning each check into an allow-list: one classifier for what a runner runs, SQL read only when
every statement parses as a plain read, and a glob with a change word in any part refused.

## 2026-12-13T06:53:18Z · CI finished at 72f025c, the sixth review's fixes
19 checks passed and 2 were skipped.

## 2026-12-13T07:23:49Z · seventh review back
Every sixth-round case held. Five gaps (SQL a dialect reads differently, functions that reach out,
SQL on tools not named for a database, interpreter builds, and smaller list gaps) fixed on the same
branch by class: SQL is read every way a dialect could and called a read only if every reading is,
whole-server allows trust only known-read SQL functions, interpreters match by family, and program
names drop Windows launcher suffixes.

## 2026-12-13T13:52:50Z · #440 shipped at 72f025c's code, round 7 moved
Jacob asked to ship #440 before the round-7 fixes were reviewed. They came back off that PR,
#440 squash-merged with CI green and released as v0.8.52, and the five findings became #441 to
#445. The fixes go up again on the restarted branch as their own draft PR.

## 2026-12-13T21:30:00Z · eighth review back (PR 446)
Near misses around round 7: quoted function names, qualified names under a whole-server allow, more
SQL writes on other tools, and the interpreter, install, remote-shell, HTTP-write and people lists.
Fixed as families with catch-alls: quoted names before a bracket stay names, whole-server allows
trust only unqualified read functions, interpreters match by family with builds on either side,
shell words count on any program, a package manager's first word that fetches packages is an
install, and any email address or phone number in a call's input reaches people.

## 2026-12-13T23:21:00Z · re-review back (PR 446)
Round 8's catch-alls over-blocked (shell words in arguments, fetch keys, addresses inside text) and
lists kept missing cases. SQL on other tools flipped: a statement word that isn't English means only a
plain read passes. Shell words count only where a subcommand goes; fetch writes come from the
request's own fields; an address or number counts only as a whole value.

## 2026-12-14T01:30:00Z · second re-review back (PR 446)
The English rule read only one dialect and counted English words used as names; it now needs every
reading to be English, skips names, and lets verbs missing SQL's own words ("Update docs") stay
English. Address lists and display names count again; fetch bodies match by key parts. Two test edits
from the last round were undone; the free-text address cases now pass on purpose, noted in the test.

## 2026-12-14T04:50:00Z · part 2 opened (#412 to #415)
PR 446 shipped at 5ed7d57's code as v0.8.53 and Gatework 24 as v0.9.2, with #448 and #449 filed from
the last review. The #412 to #415 commits were replayed onto main as their own PR.
