<!-- divio: reference -->
# The pack index

The pack index is a git repo, [brainrc/index](https://github.com/brainrc/index), with one file at
its root: `packs.json`. `brainrc search` lists what it holds and `brainrc add <pack>` installs a
pack from it at its release tag. Packs you list by hand in `packs.local.toml` work as before
([use a pack](use-a-pack.md)); `add` only writes such a table for you.

```bash
brainrc search terraform        # name, tag, tier and description of each matching pack
brainrc add terraform-aws       # by name, or by id: brainrc add brainrc/terraform-aws
```

## What `add` does

1. Finds the pack in `packs.json` and checks its `requires_api` against this core's pack API.
2. Fetches its `tag` (as a tag: a branch of that name isn't taken) into a staging clone
   (`$BRAINRC_HOME/index/staging/<name>`). If the entry records a `commit`, the tag must still
   point there: a moved tag is refused. The pack's `pack.toml` name and `id` must match the entry.
3. Checks its tier ([below](#tiers-and-signatures)): an official or verified pack's signature
   must check out, and a community pack gets a warning.
4. Validates the staged pack as `validate --pack` does. Its tests don't run, and its validator
   runs only if you already trust that pack (a default pack, or `run_validator = true` in its
   table). A pack that fails is never linked.
5. If the pack is already installed, prints the commits and installed files that change, as
   `brainrc update` does, and asks before moving it (`--yes` skips the question).
6. Moves the clone to `$BRAINRC_HOME/packs/<name>`, writes `[<name>]` with `git`, `ref` (the tag)
   and `subdir` to `packs.local.toml`, and applies. Apply links the pack and records its commit
   in `brainrc.lock`, so later applies hold it there. An apply that stops before writing anything
   (for example new permissions with no terminal to ask in) puts `packs.local.toml` and the old
   clone back. One that stops after it started writing (a file in the way of a link) keeps the
   add: fix what it names and run `brainrc apply`. A clone with local changes is never replaced.

`add` refuses a name that `packs.local.toml` already sets up from a `path` or another URL. To move
an added pack to a newer release, run `add` again once the index lists the new tag, or
`brainrc update <name>` after you change `ref`.

## Which index

`--index WHERE`, else `BRAINRC_INDEX`, else `https://github.com/brainrc/index.git`. `WHERE` is a git
URL (fetched, shallow, into `$BRAINRC_HOME/index/`), a folder holding `packs.json`, or the file
itself, so a team can keep an index of its own.

## packs.json

```json
{
  "version": 1,
  "packs": [
    {
      "name": "terraform-aws",
      "id": "brainrc/terraform-aws",
      "description": "Terraform with AWS",
      "git": "https://github.com/brainrc/packs.git",
      "tag": "v1.0.0",
      "subdir": "terraform-aws",
      "commit": "<the tag's commit, 40 hex>",
      "requires_api": "^1",
      "tier": "official",
      "bundle": "signatures/v1.0.0/terraform-aws.sigstore.json"
    }
  ]
}
```

| Key | Required | Meaning |
|---|---|---|
| `name` | yes | the pack's name: its `packs.local.toml` table and its `pack.toml` `name` |
| `git` | yes | the repo URL |
| `tag` | yes | the release tag `add` pins, written as `ref` |
| `id` | no | `<owner>/<pack>`; `add` takes it too |
| `description` | no | shown by `search` |
| `subdir` | no | the pack's folder in a repo of packs |
| `commit` | no | the commit `tag` must resolve to |
| `requires_api` | no | the pack API versions the pack works with ([compatibility](../packs.md#compatibility)) |
| `tier` | no | `official`, `verified` or `community` (the default) |
| `signer` | verified only | the pack's signing workflow, `https://github.com/OWNER/REPO/.github/workflows/FILE.yml` |
| `bundle` | official, verified | the Sigstore bundle of its signature, as a path in the index repo |

The schema is [packs.json.schema.json](../schemas/packs.json.schema.json). Keys it doesn't list are
ignored, so an index with newer keys still loads; a `version` above 1 asks you to upgrade
brainrc. Names, ids, URLs and tags are checked before anything is fetched, and text from the
index is printed with control characters shown as `?`.

## Tiers and signatures

Each entry's `tier` says who stands behind the pack:

| Tier | Who | `add` |
|---|---|---|
| `official` | brainrc's own packs: an id from the [official list](../packs.md#naming), in a `github.com/brainrc` repo | checks the signature |
| `verified` | a third party whose signing workflow the index records in `signer` | checks the signature |
| `community` | anyone else | warns, and adds it unsigned |

An index can't list an official pack id under another tier, or call a pack official that isn't;
`add` also refuses a pack whose own `pack.toml` claims an official id when the index doesn't list
it as official. A signed tier needs the entry's `id`. An entry whose tier doesn't fit can't be
added (`search` says why), and the rest of the index still works.

Official and verified packs are signed keyless with [Sigstore](https://docs.sigstore.dev/): a GitHub
Actions workflow on the release tag gets an OIDC token from GitHub (it needs
[`permissions: id-token: write`](https://docs.github.com/en/actions/reference/security/oidc)) and
signs with [`cosign sign-blob --bundle`](https://docs.sigstore.dev/quickstart/quickstart-ci/).
There are no keys to store or rotate. What it signs is four lines, the same text `add` rebuilds from
the clone it fetched:

```text
brainrc-pack v1
pack <name>
commit <the tag's commit>
tree <git rev-parse <commit>:<subdir>, or <commit>^{tree} for a pack at the repo root>
```

The tree id covers every file in the pack's folder. `add` writes those lines to a temporary file
and runs [`cosign verify-blob`](https://docs.sigstore.dev/cosign/verifying/verify/):

```bash
cosign verify-blob statement.txt --bundle <bundle> \
  --certificate-identity https://github.com/brainrc/packs/.github/workflows/sign.yml@refs/tags/<tag> \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

The identity is `https://github.com/brainrc/<repo>/.github/workflows/sign.yml` for an official
pack, or the entry's `signer`, always at `refs/tags/<tag>`, so a signature made from a branch or
another tag doesn't pass. cosign checks the bundle against Sigstore's public trust root, which it
fetches through TUF the first time, so the first check needs the network.

brainrc doesn't check certificates itself (core is standard-library Python), so a signed tier
needs [cosign installed](https://docs.sigstore.dev/cosign/system_config/installation/). Without
cosign, or when the index has no bundle for the pack, `add` refuses and says why; `--no-verify`
adds the pack anyway, with a warning. With cosign and a bundle the check always runs, and a
signature that doesn't check out stops the add, `--no-verify` or not. `brainrc update` doesn't
check signatures: it moves a pack along its `ref` in `packs.local.toml`, so run `add` again to
move a signed pack to a new release with its check.

A release is signed before the index lists it: the pack repo's signing workflow runs on the tag,
then the index records the tag, its commit, the `tier` and the `bundle` copied from that run.
Releases made before signing (Gatework's, and brainrc/packs up to v0.1.0) have no bundle. Their
ids are official, so they can't be listed as `community` either: the index lists an official pack
once a signed release of it exists.
