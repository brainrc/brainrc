<!-- divio: explanation -->
# Proposal: a lockfile and permission manifest for agent configuration

Status: draft for discussion, first written for #334. Written to share with the
[Agent Skills](https://agentskills.io) specification and the Agentic AI Foundation. Nothing here
is a standard yet; brainrc's own formats are the working implementation it is drawn from.

## The problem

Teams install agent configuration the way they once installed code: by copying files. A skill,
an agent prompt, a hook or an MCP server arrives from a repository or a marketplace, and nothing
records which version it was, whether it changed since, or what it lets an agent do. Every tool
that installs these files (plugin managers, config managers, CI setup steps) answers the same
three questions in its own way, or not at all:

1. **What exactly is installed?** The files, from which source, at which commit.
2. **Did it change?** Whether what an agent loads today is what a person reviewed.
3. **What can it do?** The hooks it runs, the MCP servers it starts, the tools it grants and the
   hosts it reaches, so that a new version that widens any of them needs a person's yes.

Package managers solved the first two with lockfiles. The third is new: an agent package's risk
is mostly in what it grants, not in its code.

## Goals and non-goals

- **Goals:** one lockfile any installer can write and any checker can verify, offline and without
  the tool that wrote it; one permission manifest an author writes and an installer verifies; a
  rule for when a change needs consent.
- **Non-goals:** a package format (the Agent Skills spec and each tool's plugin format cover that),
  a registry, signing (it layers on top, see below), or how a harness enforces a permission.

## The lockfile

A UTF-8 TOML file with deterministic output, so the same inputs give the same bytes and a diff
shows only real changes. brainrc's [`brainrc.lock`](project.md#brainrclock) is the reference, with
a [JSON Schema](schemas/brainrc.lock.schema.json) and conformance fixtures
(`tests/fixtures/lockfile/`).

```toml
version = 3
generator = "brainrc 0.8.0"     # in brainrc.lock: `brainrc = "0.8.0"`
scope = "project"                # or "user"

[packs.acme]
git = "https://github.com/acme/agent-pack.git"
ref = "v1.4.0"
commit = "753b9960c5e0d2f1a4b7c8e9d0a1b2c3d4e5f607"
subdir = "packs/acme"           # optional

[packs.acme.files]
"skills/acme-deploy/SKILL.md" = "sha256:3f1c…"

[packs.acme.permissions]
hooks = ["claude PreToolUse [Bash] python3 \"{{hooks_dir}}/acme_guard.py\""]
mcp = ["acme-jira npx -y acme-jira (env ACME_TOKEN)"]
tools = ["agent acme-reviewer: Read", "claude allow Bash(acme-status:*)"]
domains = ["acme.example.net"]

[outputs]                        # files the installer wrote into the repo
".agents/skills/acme-deploy/SKILL.md" = "sha256:3f1c…"
```

The rules that make it portable:

- **Sources are pinned by content.** A git source records the ref asked for and the commit it
  resolved to; a frozen install fetches the commit, never the ref. A local source records its path.
- **Every installed file is hashed**: `sha256:` and 64 lowercase hex digits of its bytes, keyed by
  its path in the source with `/`. Paths are relative and never climb out (`..`) or start at a root.
- **Outputs are owned.** Files the installer wrote are listed with their hashes, so it updates or
  removes only its own files and reports anything else as a conflict.
- **Nothing personal.** No timestamps, host or user names, credentials, or user names in URLs.
- **Versioned.** A reader refuses a `version` newer than it knows and says what wrote it.

## The permission manifest

The lock's `permissions` table is computed by the installer from the package itself. This
proposal adds that the author also states it, in `permissions.toml` beside the package, with the
same four lists. brainrc core doesn't read that file yet: it is a convention of brainrc's official
packs, where each pack's own test holds it to what brainrc computes (for example
[`go/permissions.toml`](https://github.com/brainrc/packs/blob/main/go/permissions.toml) and
[`go/tests/test_pack.py`](https://github.com/brainrc/packs/blob/main/go/tests/test_pack.py)).

```toml
hooks = []
mcp = ["acme-jira npx -y acme-jira (env ACME_TOKEN)"]
tools = ["agent acme-reviewer: Read, Grep"]
domains = []
```

| List | Holds |
|---|---|
| `hooks` | each command a harness runs on its own, with the harness, event and matcher |
| `mcp` | each MCP server: its command or URL, and the environment variable names it reads |
| `tools` | each tool an agent, skill or command is granted, and each settings grant (allow, ask, deny) |
| `domains` | each host an MCP server or a grant reaches |

The proposed rule: the package's own tests fail when the manifest and what the installer computes
differ, so a reviewer reads one short file instead of the whole package. That is how brainrc's
official packs work today; an installer checking the manifest itself is part of the proposal.

## When a change needs consent

Comparing the new lock's permissions with the old one's, per package:

- An **added** entry widens what the package can do. An interactive install lists it and asks; an
  unattended one refuses unless told to accept it (brainrc's `--yes`).
- A **removed** entry narrows it, so it is listed and needs nothing, with one exception: removing a
  `deny` or `ask` grant from `tools` lifts a restriction, so it widens and asks like an added entry.
- A package new to an existing lock has no earlier entry: everything it grants counts as added and
  asks.
- Only a first install, with no lock at all, has nothing to compare with: every package's
  permissions are listed once and recorded as the baseline.
- A frozen install trusts the committed lock: review happens when the lock changes, in the pull
  request.

## Signing and attestation

The lock pins content; it doesn't say who published it. A source can add a signature or a
provenance attestation (Sigstore, SLSA) over its commit, and a checker verifies it before trusting
the hashes. That stays outside the lockfile so each ecosystem can use what it already has.

## Questions for the specification

1. **Where the manifest lives.** Beside `SKILL.md` per skill, or once per package? brainrc uses one
   per package, because hooks and servers belong to the package, not to one skill.
2. **The entry grammar.** brainrc's entries are human-readable strings. A standard may want them
   structured (`{harness, event, matcher, command}`) at the cost of a longer file.
3. **`allowed-tools`.** The Agent Skills spec's `allowed-tools` is one source of the
   `tools` list; harness settings grants are another. Should the spec name both?
4. **TOML or JSON.** TOML diffs well and allows a comment line; JSON is what most tools parse
   without a dependency.

Comments are welcome as a [new issue](https://github.com/brainrc/brainrc/issues/new) on brainrc.
