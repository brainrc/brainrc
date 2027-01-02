"""Risk tiers for the guard's findings (E34, #407): which asks are hard stops, and the parsed checks
for `git push` and `gh pr` (#411).

A hard stop asks in every mode, and nothing covers it: not an allow rule, a gate or trusted mode.
Tier 2 asks unless an allow rule covers it. Tier 1 is routine work, allowed in balanced and trusted
mode: a plain push of a branch of yours to origin that isn't the default or a protected name, and
`gh pr create --draft`. Anything this module can't read for sure is a hard stop or tier 2, never
tier 1. Stdlib only: the hooks run without brainrc.
"""

from __future__ import annotations

import fnmatch
from pathlib import Path

import guard_common

HARD, TIER2, TIER1 = "hard", "tier2", "tier1"
# Core rules a hard stop never loosens (docs/guardrails.md). The rest ask at tier 2.
HARD_RULES = frozenset(
    {
        "git-reset-hard",
        "git-clean",
        "gh-issue",
        "gh-release",
        "gh-repo",
        "gh-secret",
        "gh-workflow",
        "gh-api-write",
        "publish",
        "terraform-apply",
        "terraform-state",
        "terraform-workspace",
        "argocd-app",
        "argocd-config",
        "flux",
        "aws-secret-read",
        "aws-write",
        "kubectl-write",
        "helm-write",
        "db-migration",
        "sql-write",
        "host-power",
        "rm-rf",
        "gate-approve",
        "guard-mode",
        "git-push-risky",
        "gh-pr-risky",
        "unparsed",
    }
)
PROTECTED = (
    "main",
    "master",
    "trunk",
    "develop",
    "development",
    "production",
    "prod",
    "staging",
    "stable",
    "release",
    "release/*",
    "releases/*",
    "hotfix/*",
)
PUSH_PLAIN_LONG = {
    "--set-upstream",
    "--verbose",
    "--quiet",
    "--progress",
    "--no-progress",
    "--porcelain",
    "--dry-run",
    "--no-verify",
    "--verify",
    "--atomic",
    "--no-atomic",
    "--ipv4",
    "--ipv6",
}
# Long options that change only how a push is sent or checked; anything else is a hard stop, since
# git takes a shortened option (`--del` is --delete) and some options push or delete many refs.
PUSH_TIER2_LONG = {"--repo", "--push-option", "--signed", "--no-signed", "--thin", "--no-thin"}
PUSH_VALUE_LONG = {"--repo", "--push-option", "--signed"}
PUSH_PLAIN_SHORT = set("uvqn46")
# Characters a refspec or remote can hold that the shell or git expands into something else:
# @ is HEAD, {a,b} and $X are expanded by the shell, *?[ are globs.
EXPANDS = set("@{}$*?[]~^")
# Ref namespaces git looks in when a destination isn't a full ref (git rev-parse's rules), and
# others hosts and tools use; a destination starting with one isn't a plain branch.
REF_PREFIXES = (
    "refs/",
    "tags/",
    "remotes/",
    "notes/",
    "replace/",
    "bisect/",
    "pull/",
    "merge-requests/",
    "for/",
    "changes/",
)
SPECIAL_REFS = {"HEAD", "FETCH_HEAD", "ORIG_HEAD", "MERGE_HEAD", "stash"}
PUSH_DEFAULTS = {"simple", "current", "upstream", "tracking"}
PR_HARD = {"merge", "close", "reopen", "comment", "review", "lock", "unlock"}
PR_PEOPLE = {"-r", "--reviewer", "-a", "--assignee", "-R", "--repo", "-H", "--head"}
# gh pr create's short flags that take a value (-t title, -B base, ...) and those that don't.
PR_VALUE_SHORT = set("aBbFHlmprtTR")
PR_BOOL_SHORT = set("dfew")
PR_VALUE_LONG = {
    "--title",
    "--body",
    "--body-file",
    "--base",
    "--label",
    "--milestone",
    "--project",
    "--template",
    "--recover",
}


def tier(rule: str) -> str:
    return HARD if rule in HARD_RULES else TIER2


def git_args(seg: list[str]) -> tuple[list[str], Path | None, bool] | None:
    """(the args after `git`, the -C directory, whether only safe global options came before), or
    None when the segment isn't a git command. `-c` and the like can run code, so they aren't safe."""
    if not seg or Path(seg[0]).name != "git":
        return None
    i, where, safe = 1, None, True
    while i < len(seg) and seg[i].startswith("-"):
        if seg[i] == "-C" and i + 1 < len(seg):
            where = Path(seg[i + 1]) if where is None else where / seg[i + 1]
            i += 2
            continue
        if seg[i] not in ("--no-pager", "--no-optional-locks"):
            safe = False
        i += 2 if seg[i] in ("-c", "--git-dir", "--work-tree", "--namespace") else 1
    return seg[i:], where, safe


def _config_options(seg: list[str]) -> list[tuple[str, str]]:
    """(key, value) for each `-c key=value` before the git subcommand; `--config-env` and `-c` with
    no value read as values the guard can't settle."""
    pairs, i = [], 1
    while i < len(seg) and seg[i].startswith("-"):
        opt = seg[i]
        if opt == "-c" and i + 1 < len(seg):
            key, eq, value = seg[i + 1].partition("=")
            pairs.append((key, value if eq else "true"))
            i += 2
            continue
        if opt.startswith("--config-env"):
            spec = opt.split("=", 1)[1] if "=" in opt else (seg[i + 1] if i + 1 < len(seg) else "")
            pairs.append((spec.split("=", 1)[0], "unreadable"))
            i += 1 if "=" in opt else 2
            continue
        i += 2 if opt in ("-C", "--git-dir", "--work-tree", "--namespace") else 1
    return pairs


def _refs(gdir: Path) -> tuple[str | None, str | None]:
    """(the current branch, origin's default branch) from the repo's files; None when unknown."""
    head = guard_common.read(gdir / "HEAD").strip()
    current = head[len("ref: refs/heads/") :] if head.startswith("ref: refs/heads/") else None
    origin_head = guard_common.read(guard_common.common_dir(gdir) / "refs/remotes/origin/HEAD").strip()
    default = (
        origin_head[len("ref: refs/remotes/origin/") :] if origin_head.startswith("ref: refs/remotes/origin/") else None
    )
    return current, default or None


def _local_branch(gdir: Path, name: str) -> bool:
    common = guard_common.common_dir(gdir)
    if (common / "refs" / "heads" / name).is_file():
        return True
    return any(line.endswith(f" refs/heads/{name}") for line in guard_common.read(common / "packed-refs").splitlines())


def protected(name: str) -> bool:
    return any(fnmatch.fnmatchcase(name, p) for p in PROTECTED)


def push(seg: list[str], cwd: Path) -> tuple[str, str]:
    """(tier, why) for a `git push` simple command, read from its flags, refspecs and the repo."""
    parsed = git_args(seg)
    if parsed is None or not parsed[0] or parsed[0][0] != "push":
        return HARD, "git push that can't be read"
    args, where, safe = parsed
    positional, plain = [], safe
    i = 1
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            positional += args[i:]
            break
        if a.startswith("--"):
            name = a.split("=", 1)[0]
            if name in PUSH_PLAIN_LONG:
                continue
            if name == "--recurse-submodules" and a.split("=", 1)[1:] in (["check"], ["no"]):
                plain = False
                continue
            if name not in PUSH_TIER2_LONG:
                return HARD, f"git push {name} can push or delete more than one branch"
            plain = False
            if name in PUSH_VALUE_LONG and "=" not in a:
                i += 1
        elif a.startswith("-") and a != "-":
            for k, letter in enumerate(a[1:], 1):
                if letter == "o":  # -o <option> or -o<option>
                    plain = False
                    i += 0 if a[k + 1 :] else 1
                    break
                if letter not in PUSH_PLAIN_SHORT:
                    return HARD, f"git push -{letter} can overwrite or delete what others have"
        else:
            positional.append(a)
    if any(set(p) & EXPANDS for p in positional):
        return HARD, "git push of a ref or remote the shell or git expands (@, {}, $, ~, ^ or a glob)"
    gdir = guard_common.git_dir(cwd / where if where else cwd)
    if gdir is None:
        return HARD, "git push outside a repository brainrc can read"
    current, default = _refs(gdir)
    if default is None:
        return HARD, (
            "git push, and origin's default branch isn't known here (`git remote set-head origin --auto` records it)"
        )
    config = guard_common.config_values(gdir)
    for key, value in _config_options(seg):  # `git -c push.default=matching push` counts as config
        parts = key.split(".")
        if len(parts) >= 2:
            sec = (parts[0].lower(), ".".join(parts[1:-1]))
            config.setdefault(sec, {}).setdefault(parts[-1].lower(), []).append(value)
    last = lambda sec, key, fallback="": (config.get(sec, {}).get(key) or [fallback])[-1]  # noqa: E731
    remote, refspecs = (positional[0], positional[1:]) if positional else (None, [])
    if remote is None:
        branch = ("branch", current or "")
        remote = last(branch, "pushremote") or last(("remote", ""), "pushdefault") or last(branch, "remote") or "origin"
    dests = []
    if not refspecs:
        remote_conf = config.get(("remote", remote), {})
        if remote_conf.get("push") or last(("remote", remote), "mirror", "false").lower() not in (
            "false",
            "no",
            "off",
            "0",
        ):
            return HARD, f"git push with remote.{remote}.push or mirror set pushes what that config says"
        modes = config.get(("push", ""), {}).get("default") or ["simple"]
        if "matching" in modes:
            return HARD, "git push with push.default=matching pushes every branch, the default too"
        if len(set(modes)) > 1 or not set(modes) <= PUSH_DEFAULTS:
            return TIER2, "git push with a push.default the guard can't settle"
        if current is None:
            return TIER2, "git push from a detached HEAD"
        merge = last(("branch", current), "merge")
        dests.append(
            merge[len("refs/heads/") :]
            if modes[0] in ("upstream", "tracking") and merge.startswith("refs/heads/")
            else current
        )
    for spec in refspecs:
        if spec.startswith("+"):
            return HARD, f"git push {spec} forces a ref"
        src, _, dst = spec.partition(":")
        if not src:
            return HARD, f"git push {spec} deletes a branch on the remote"
        if ":" in dst:
            return HARD, f"git push {spec} can't be read"
        dst = dst or src
        if src == "HEAD":
            if current is None:
                return TIER2, "git push from a detached HEAD"
            src = current
        if dst == "HEAD":
            dst = current or ""
        for prefix in ("refs/heads/", "heads/"):
            if dst.startswith(prefix):
                dst = dst[len(prefix) :]
                break
        if not dst or dst.startswith(REF_PREFIXES) or dst in SPECIAL_REFS:
            return HARD, f"git push {spec} writes a ref that may not be a branch"
        if not _local_branch(gdir, src.removeprefix("refs/heads/")):
            plain = False  # a tag, a commit or a branch that isn't here
        dests.append(dst)
    for dst in dests:
        if dst == default:
            return HARD, f"git push to {dst}, origin's default branch"
    if remote != "origin":
        return TIER2, f"git push to {remote}, not origin"
    if any(protected(d) for d in dests):
        return TIER2, "git push to a protected branch name"
    return (TIER1, "git push of a branch of yours to origin") if plain else (TIER2, "git push with options")


def gh_pr(seg: list[str]) -> tuple[str, str]:
    """(tier, why) for a `gh pr <sub>` simple command: a draft PR is tier 1."""
    if not seg or Path(seg[0]).name != "gh" or seg[1:2] != ["pr"]:
        return HARD, "gh pr call that can't be read"
    sub, draft, other, i = "", False, False, 2
    while i < len(seg):
        t = seg[i]
        i += 1
        if t == "--":
            break
        if t.startswith("--"):
            name, eq, value = t.partition("=")
            if name == "--draft":
                draft = not eq or value.lower() in ("true", "1", "t")
            elif name in PR_PEOPLE or name in PR_VALUE_LONG:
                other = other or name in PR_PEOPLE
                i += 0 if eq else 1  # the value is the next word
        elif t.startswith("-") and t != "-":
            for k, letter in enumerate(t[1:], 1):
                if f"-{letter}" in PR_PEOPLE:
                    other = True
                if letter == "d" and t == "-d":
                    draft = True
                if letter in PR_VALUE_SHORT:
                    i += 0 if t[k + 1 :] else 1
                    break
                if letter not in PR_BOOL_SHORT:
                    other = True
        elif not sub:
            sub = t
    if sub in PR_HARD:
        return HARD, f"gh pr {sub} acts on a pull request where people see it"
    if sub != "create":
        return TIER2, f"gh pr {sub or '(no subcommand)'} changes a pull request"
    if not draft or other:
        return TIER2, "gh pr create opens a pull request for review"
    return TIER1, "gh pr create --draft"


def plain(reading: guard_common.Reading) -> bool:
    """The command is read whole and does nothing the guard can't see: every simple command runs as
    written (no substitution, subshell or command handed to a shell), no heredoc or here-string, no
    redirect but to /dev/null or another stream, on one line with no backslash."""
    if reading.unreadable or "(" in reading.flow or any(c in reading.text for c in "\n\r\\"):
        return False
    for s in reading.commands:
        if (
            s.depth
            or s.opened
            or s.stdin is not None
            or not s.words
            or any(guard_common.SUBSTITUTED in w for w in s.words)
        ):
            return False
        if s.writes() or any(op.endswith("<") or op.endswith("<>") for op, _ in s.redirects):
            return False
    return bool(reading.commands)
