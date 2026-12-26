# brainrc check

Checks a repository's agent config files against `brainrc.lock` on every pull request, and posts
what drifted and which pack permissions the PR adds or removes as one comment, kept current. A
clean PR gets no comment. It runs [brainrc](https://github.com/brainrc/brainrc) v{{version}};
each brainrc release publishes a new version here.

```yaml
on: pull_request
permissions: { contents: read, pull-requests: write }
jobs:
  brainrc:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@<sha>
      - uses: brainrc/check-action@v{{version}}
        # with:
        #   path: .                 # the folder with brainrc.toml (default: the repository root)
        #   comment: "false"        # only fail the job
        #   fail-on-drift: "false"  # only comment
```

| Input | Default | What it does |
|---|---|---|
| `path` | `.` | The folder holding `brainrc.toml` and `brainrc.lock`. |
| `comment` | `"true"` | Comment on the PR when something drifted or a permission changed. |
| `fail-on-drift` | `"true"` | Fail the job when `brainrc check` finds a difference. |
| `token` | `github.token` | The token that writes the comment (pull-requests write). |
| `python-version` | `""` | A Python 3.11+ to set up; empty uses the runner's `python3`. |

Output `exit-code` is `brainrc check`'s: 0 in sync, 1 drifted.

Run it on `pull_request`, never `pull_request_target`: that runs with a write token on the base
branch, and the action reads the PR's files. A fork's pull request gets a read-only token, so the
job fails or passes without a comment there.

This repository holds only this action's metadata. The action is brainrc's own
(`brainrc/brainrc/.github/actions/check`), pinned to the commit of brainrc v{{version}}; see
[brainrc's docs](https://github.com/brainrc/brainrc/blob/main/docs/project.md#checking-for-drift-in-ci).
Issues go to [brainrc](https://github.com/brainrc/brainrc/issues).
