---
bump: patch
---
- Pack tiers and signatures: each pack index entry has a `tier` (`official`, `verified` or
  `community`). `brainrc add` checks an official or verified pack's keyless Sigstore signature with
  `cosign verify-blob`, against the signing workflow at the release tag and GitHub Actions' OIDC
  issuer; without cosign it refuses unless you pass `--no-verify`. Community packs get a warning,
  and `search` shows each pack's tier. The signed statement and identities are in
  `docs/packs/pack-index.md#tiers-and-signatures` (#319).
