---
bump: patch
---
- Each `docs/enforcement.md` row ends with the hash of its rule, so a reworded rule fails
  `test_enforcement` until its row is checked again; `--hashes` prints them (#459).
- The `check` action (`brainrc/brainrc/.github/actions/check@<tag>`) runs `brainrc check` on a pull
  request and posts what drifted and the pack permissions the PR adds or removes as one comment it
  keeps current; a PR that adds the first lock lists everything it grants, and a clean PR gets none
  (#326).
- A draft proposal, `docs/lockfile-standard.md`: `brainrc.lock` and the permission manifest as an
  open standard for any tool that installs agent configuration (#334).
