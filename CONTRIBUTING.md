# Contributing

Thanks for helping. This page covers setup and how a change gets in. The rules for what a
change may contain live in one place, [AGENTS.md](AGENTS.md), and apply to people and AI
assistants alike. Read it before your first change.

## Setup

```bash
git clone <this-repo> brainrc
cd brainrc
python3 -m pip install pre-commit
pre-commit install
```

You need Python 3.11+. The pre-commit hooks run gitleaks, `brainrc validate`, the tests, Ruff and
Pyright on the main code (pre-commit installs them in its own environment; brainrc never imports
them), and a check for home-directory paths on every commit.

To keep your employer's or clients' names out of the repo, list them in `tripwires.local.toml`
at the repo root. Git ignores the file, and `validate` fails on any tracked file that contains
one of the terms, in its name or text, ignoring case:

```toml
terms = ["Initech", "initech.internal"]
```

CI runs the same check on every pull request, with the terms from the `TRIPWIRE_TERMS` repository
secret (one per line), so a change made in the cloud or on github.com can't skip it. Its log gives
each match's file, line and term number (`local tripwire #2`, counted in the secret's order), never
the term. Pull requests from forks can't read the secret, so for them it runs on the merge to `main`.
While the secret isn't set, the check skips with a notice instead of failing.

## Making a change

1. Branch from `main`.
2. Make the change. Content that only fits your team or employer belongs in a pack, not here
   ([packs](docs/packs.md), [tutorial](docs/tutorial.md)).
3. Add a changelog fragment, `changelog.d/<branch>.md`, with its `bump` (`patch` or `minor`,
   policy at the top of `CHANGELOG.md`) and your entry ([format](changelog.d/README.md)).
   Don't edit `VERSION` or `CHANGELOG.md`; the release does. If `validate` says the plugin
   manifests or package.json are stale (you changed hooks), run `python3 scripts/brainrc.py plugin`.
4. Run the checks:

   ```bash
   python3 scripts/brainrc.py validate
   python3 -m unittest discover -s tests
   python3 scripts/check_tutorial.py
   ruff check && ruff format --check && pyright && pyright -p tests   # dev only: python3 -m pip install ruff==0.16.9 pyright==1.1.414
   actionlint -shellcheck= -pyflakes= && zizmor --offline --no-config .github   # if you changed .github/: python3 -m pip install actionlint-py==1.7.12.25 zizmor==1.34.0
   ```

   Ruff and Pyright read their settings from `pyproject.toml` and check `brainrc/`, `scripts/`,
   `overrides/` and `tests/`; `ruff format` sets the layout, and `tests/pyrightconfig.json` holds the
   tests' type settings. A finding you can't fix gets a line comment that says why,
   `# noqa: <code> - why` or `# pyright: ignore[<rule>] - why`, and Pyright fails on one no longer needed.
   A zizmor finding you keep on purpose gets `# zizmor: ignore[<audit>] why` on a line of the finding.

   If your change means to move a guard decision, `tests/test_guard_corpus.py` lists the ordinary
   commands it moves: run `python3 tests/guard_corpus.py --write` and say why in the pull request.

   If you changed `docs/tutorial.md` or how `brainrc` installs packs, also run
   `dev/specs/013-tutorial/run-tutorial.sh`.
5. Open a pull request that says why, what changed, and how to verify it, with `Closes #N`
   for the issue. CI runs the same checks.

The `risk` workflow labels each PR `risk:low`, `risk:medium` or `risk:high` from
`brainrc risk`. Docs, examples and test data are low; any change to code, tests included, is at
least medium. Once the repo turns auto-merge on, a low-risk PR by the repo's owner merges by itself
once `validate` passes, and that merge cuts a release like any other; until then every PR, and
always medium and high, waits for the maintainer, who also owns every high-risk path in `.github/CODEOWNERS`.
Add the `needs-human` label to keep any PR for a person ([review by risk](docs/guardrails.md#review-by-risk)).

PRs are **squash-merged**: one commit per change on `main`, titled by the PR. A Gatework
branch's checkpoint commits stay on the branch; its `dev/specs/<slug>/` folder carries the record.

## Releases

Every merge to `main` is a release. `.github/workflows/release.yml` runs
`python3 scripts/brainrc.py release`, which folds the fragments into `CHANGELOG.md`, bumps
`VERSION` by the largest `bump`, and regenerates the plugin manifests and package.json. It then commits
`Release vX.Y.Z` and tags `vX.Y.Z`, then creates a GitHub Release for the tag with that version's
`CHANGELOG.md` section as its notes (`python3 scripts/brainrc.py release --notes X.Y.Z` prints them).
It then builds the sdist and wheel from the tag (`scripts/check_dist.py` checks them), attaches
them to the GitHub Release, and publishes them to [PyPI](https://pypi.org/project/brainrc/) by
trusted publishing: the `pypi` job runs in GitHub environment `pypi` with an OIDC token, and the
workflow holds no PyPI token. Last, it writes `Formula/brainrc.rb` for the release
(`scripts/homebrew_formula.py`, pointing at the PyPI sdist), installs and tests it with Homebrew,
and pushes it to [brainrc/homebrew-tap](https://github.com/brainrc/homebrew-tap) over HTTPS with the
token in secret `HOMEBREW_TAP_TOKEN` (fine-grained, Contents read and write on the tap only); without
that secret the step skips with a notice. Each run works on the
version in `VERSION` at `main`'s tip: a tag without a release, a missing asset or a missing PyPI
upload of that version gets it on the next run, or when you run the workflow by hand (**Actions →
release → Run workflow**). If publishing fails, run it again before the next merge; once `VERSION`
moves on, the earlier version stays off PyPI. Users pin a tag ([install](docs/install.md)). The release
commit and tag go to `main` with a deploy key, secret `RELEASE_DEPLOY_KEY` in GitHub environment
`release` (deployments from `main` only). An existing tag must be on the commit that set `VERSION`,
or the run fails. When `main` and the `v*` tags have rulesets, put **Deploy keys**, not GitHub
Actions, on their bypass lists: any workflow's `GITHUB_TOKEN` with `contents: write`, a pull request's
included, could push past the rule as GitHub Actions. Without the key the workflow pushes with
`GITHUB_TOKEN`, which works only while no rule protects `main`.

After each release, the `docs` workflow builds the docs site from the new tag (`mkdocs.yml`, one
version per minor release with mike) and pushes it to the `gh-pages` branch. GitHub Pages serves
it at https://brainrc.github.io/brainrc/.
Preview locally with `pip install --require-hashes -r .github/docs-requirements.txt && mkdocs serve`.

Gatework, the default pack, is released the same way from
[brainrc/gatework](https://github.com/brainrc/gatework). To ship a new Gatework release with
core, bump `ref` under `[gatework]` in `packs.toml` to its tag, in a PR with its own fragment.

Before merging a PR whose fragment says `bump: minor` (or one that moves the Gatework `ref` in
`packs.toml`, which changes Gatework's roles, references, or templates), run the sandbox evals in Claude Code and grade them
([evals](docs/evals.md)). Record the run in [docs/e2e-runs.md](docs/e2e-runs.md). Unit tests
show that the syncer works, and only evals show that the agent still behaves.

## Using Gatework

You can let Gatework do the work: in an AI tool with this repo installed, run
`/brainrc-work gh:<issue>`. It stops for your approval at the spec, the plan, and delivery. It writes
its record (spec, plan, verification, retro) to `specs/<slug>/` in a project, but AGENTS.md names
`dev/specs/` as this repo's specs directory, so here the records and living specs go straight to
`dev/specs/`, out of the way of people reading the repo. The PR carries the folder so reviewers can
see why each change was made; `python3 scripts/retro_report.py --root dev/specs` rolls them up.
See [docs/gatework.md](docs/gatework.md).

## Where things are

Start with the [architecture overview](docs/architecture.md). File formats are in
[docs/formats.md](docs/formats.md).
