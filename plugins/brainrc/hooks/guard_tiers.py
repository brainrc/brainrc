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
HARD_RULES = frozenset({
    "git-reset-hard", "git-clean", "gh-issue", "gh-release", "gh-repo", "gh-secret", "gh-workflow",
    "gh-api-write", "publish", "terraform-apply", "terraform-state", "terraform-workspace", "argocd-app",
    "argocd-config", "flux", "aws-secret-read", "aws-write", "kubectl-write", "helm-write", "db-migration",
    "sql-write", "host-power", "rm-rf", "git-push-risky", "gh-pr-risky", "unparsed",
})
PROTECTED = ("main", "master", "trunk", "develop", "development", "production", "prod", "staging",
             "stable", "release", "release/*", "releases/*", "hotfix/*")
PUSH_HARD_LONG = {"--force", "--force-with-lease", "--force-if-includes", "--delete", "--mirror", "--all",
                  "--branches", "--prune", "--tags", "--follow-tags", "--receive-pack", "--exec"}
PUSH_PLAIN_LONG = {"--set-upstream", "--verbose", "--quiet", "--progress", "--no-progress", "--porcelain",
                   "--dry-run", "--no-verify", "--verify", "--atomic", "--no-atomic", "--ipv4", "--ipv6"}
PUSH_PLAIN_SHORT = set("uvqn46")
PR_HARD = {"merge", "close", "reopen", "comment", "review", "lock", "unlock"}
PR_PEOPLE = {"-r", "--reviewer", "-a", "--assignee", "-R", "--repo", "-H", "--head"}
SAFE_REDIRECT = ("2>&1", ">&2", "1>&2")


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


def _refs(gdir: Path) -> tuple[str | None, str | None]:
    """(the current branch, origin's default branch) from the repo's files; None when unknown."""
    head = guard_common.read(gdir / "HEAD").strip()
    current = head[len("ref: refs/heads/"):] if head.startswith("ref: refs/heads/") else None
    origin_head = guard_common.read(guard_common.common_dir(gdir) / "refs/remotes/origin/HEAD").strip()
    default = origin_head[len("ref: refs/remotes/origin/"):] if origin_head.startswith("ref: refs/remotes/origin/") else None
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
            if name in PUSH_HARD_LONG or name.startswith("--force"):
                return HARD, f"git push {name} can overwrite or delete what others have"
            if name not in PUSH_PLAIN_LONG:
                plain = False
                if name in ("--repo", "--push-option", "--recurse-submodules", "--signed") and "=" not in a:
                    i += 1
        elif a.startswith("-") and a != "-":
            letters = set(a[1:])
            if letters & {"f", "d"}:
                return HARD, "git push -f or -d can overwrite or delete what others have"
            if not letters <= PUSH_PLAIN_SHORT:
                plain = False
                if "o" in letters and a.endswith("o"):
                    i += 1
        else:
            positional.append(a)
    gdir = guard_common.git_dir(cwd / where if where else cwd)
    if gdir is None:
        return HARD, "git push outside a repository brainrc can read"
    current, default = _refs(gdir)
    if default is None:
        return HARD, ("git push, and origin's default branch isn't known here "
                      "(`git remote set-head origin --auto` records it)")
    config = guard_common.git_config(gdir)
    remote, refspecs = (positional[0], positional[1:]) if positional else (None, [])
    if remote is None:
        branch = config.get(("branch", current or ""), {})
        remote = branch.get("pushremote") or config.get(("remote", ""), {}).get("pushdefault") \
            or branch.get("remote") or "origin"
    dests = []
    if not refspecs:
        mode = config.get(("push", ""), {}).get("default", "simple")
        if mode == "matching":
            return HARD, "git push with push.default=matching pushes every branch, the default too"
        if current is None:
            return TIER2, "git push from a detached HEAD"
        merge = config.get(("branch", current), {}).get("merge", "")
        dests.append(merge[len("refs/heads/"):] if mode == "upstream" and merge.startswith("refs/heads/") else current)
    for spec in refspecs:
        if spec.startswith("+") or "*" in spec:
            return HARD, f"git push {spec} forces or pushes many refs"
        src, _, dst = spec.partition(":")
        if not src:
            return HARD, f"git push {spec} deletes a branch on the remote"
        dst = dst or src
        if src == "HEAD":
            if current is None:
                return TIER2, "git push from a detached HEAD"
            src = current
        if dst == "HEAD":
            dst = current or ""
        dst = dst[len("refs/heads/"):] if dst.startswith("refs/heads/") else dst
        if dst.startswith("refs/") or not dst:
            return HARD, f"git push {spec} writes a ref that isn't a branch"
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
    words = [t for t in seg[2:] if not t.startswith("-")]
    sub = words[0] if words else ""
    if sub in PR_HARD:
        return HARD, f"gh pr {sub} acts on a pull request where people see it"
    if sub != "create":
        return TIER2, f"gh pr {sub} changes a pull request"
    flags = {t.split("=", 1)[0] for t in seg[2:] if t.startswith("-")}
    if not flags & {"-d", "--draft"} or flags & PR_PEOPLE:
        return TIER2, "gh pr create opens a pull request for review"
    return TIER1, "gh pr create --draft"


def plain_command(command: str) -> str | None:
    """command with harmless redirections taken out, or None when it does something the guard
    can't see whole: substitutions, here-docs, redirection to a file, several lines."""
    text = command
    for r in SAFE_REDIRECT:
        text = text.replace(r, " ")
    for null in ("2>/dev/null", "&>/dev/null", ">/dev/null", "2> /dev/null", "> /dev/null"):
        text = text.replace(null, " ")
    if any(c in text for c in "\n\r`<>\\") or "$(" in text:
        return None
    return text
