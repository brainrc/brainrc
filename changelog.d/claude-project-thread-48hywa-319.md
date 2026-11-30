---
bump: patch
---
- Pack tiers and signatures: each pack index entry has a `tier` (`official`, `verified` or
  `community`). `brainrc add` checks an official or verified pack's keyless Sigstore signature with
  `cosign verify-blob`, against the signing workflow at the release tag and GitHub Actions' OIDC
  issuer; without cosign or a bundle it refuses unless you pass `--no-verify`, and a check that
  fails always stops it. An entry whose tier doesn't fit the pack can't be added, and `add` refuses
  a pack whose `pack.toml` claims an official id the index doesn't list as official. Community
  packs get a warning,
  and `search` shows each pack's tier. The signed statement and identities are in
  `docs/packs/pack-index.md#tiers-and-signatures` (#319).
