---
bump: patch
---
- `brainrc search` and `brainrc add <pack>` read `packs.json` from the pack index (brainrc/index by
  default; `--index` or `BRAINRC_INDEX` names a git URL, folder or file). `add` fetches the pack's
  release tag into a staging clone, checks the commit the index records, `subdir` and
  `requires_api`, validates the pack without running its tests, shows the commits and files that
  change when it is already installed, then writes `packs.local.toml` and applies, which records
  the commit in `brainrc.lock`; an apply that stops before writing puts both back. Schema in
  `docs/schemas/packs.json.schema.json`, guide in `docs/packs/pack-index.md` (#187).
