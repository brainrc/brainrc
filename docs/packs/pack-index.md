<!-- divio: reference -->
# The pack index

The pack index is a git repo, [brainrc/index](https://github.com/brainrc/index), with one file at
its root: `packs.json`. `brainrc search` lists what it holds and `brainrc add <pack>` installs a
pack from it at its release tag. Packs you list by hand in `packs.local.toml` work as before
([use a pack](use-a-pack.md)); `add` only writes such a table for you.

```bash
brainrc search terraform        # name, tag and description of each matching pack
brainrc add terraform-aws       # by name, or by id: brainrc add brainrc/terraform-aws
```

## What `add` does

1. Finds the pack in `packs.json` and checks its `requires_api` against this core's pack API.
2. Fetches its `tag` into a staging clone (`$BRAINRC_HOME/index/staging/<name>`). If the entry
   records a `commit`, the tag must still point there: a moved tag is refused.
3. Validates the staged pack as `validate --pack` does, without running its validator or its
   tests, since you haven't trusted it yet. A pack that fails is never linked.
4. If the pack is already installed, prints the commits and installed files that change, as
   `brainrc update` does, and asks before moving it (`--yes` skips the question).
5. Moves the clone to `$BRAINRC_HOME/packs/<name>`, writes `[<name>]` with `git`, `ref` (the tag)
   and `subdir` to `packs.local.toml`, and applies. Apply links the pack and records its commit
   in `brainrc.lock`, so later applies hold it there. A refused or failed apply (for example new
   permissions with no terminal to ask in) puts `packs.local.toml` and the old clone back.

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
      "tag": "terraform-aws-v1.0.0",
      "subdir": "terraform-aws",
      "commit": "<the tag's commit, 40 hex>",
      "requires_api": "^1"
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

The schema is [packs.json.schema.json](../schemas/packs.json.schema.json). Keys it doesn't list are
ignored, so an index with newer keys still loads; a `version` above 1 asks you to upgrade
brainrc. Names, ids, URLs and tags are checked before anything is fetched, and text from the
index is printed with control characters shown as `?`.
