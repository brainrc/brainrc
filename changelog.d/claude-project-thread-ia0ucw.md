---
bump: patch
---
- The check action can be listed on GitHub Marketplace (#326): `examples/check-action` holds the
  brainrc/check-action repository, whose `action.yml` is one step, brainrc's own
  `.github/actions/check` pinned to a release commit. `scripts/check_action_repo.py` writes it for a
  release, and release.yml's `check-action` job pushes, tags and releases it on every brainrc
  release, with secret `CHECK_ACTION_TOKEN`; without the secret it skips with a notice.
