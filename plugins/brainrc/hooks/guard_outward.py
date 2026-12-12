#!/usr/bin/env python3
"""Claude Code PreToolUse hook for Bash and MCP tools: require confirmation for outward or
destructive actions.

Reads the hook payload (JSON) on stdin. For risky commands, prints a PreToolUse decision of
"ask" so the harness prompts the user even if the model skipped its own approval step.
Everything else produces no output, leaving the normal permission flow unchanged.

Covers git/GitHub, package and image publishing, Terraform/OpenTofu/Terragrunt, Kubernetes,
Helm, Argo CD, Flux, AWS CLI writes and secret reads, database migrations and SQL against
non-local databases, and host reboot/poweroff. Commands wrapped in
`sh -c '...'`, `eval`, `$(...)`, or backticks are checked too. MCP tools whose name contains a
write verb (create, update, send, merge, ...) are asked about, except on local-only servers.
Dry runs and clearly local-only operations pass through without a prompt.

Packs add rules of their own as [[guard.deny]] and [[guard.ask]] in pack.toml (#141): `brainrc
apply` renders them, each with its pack's [scope], into $BRAINRC_HOME/guard-rules.json, and this
hook matches them against every command it unwraps and every MCP tool name. A deny from a pack
wins over any ask; a rule whose scope doesn't match where the command runs is skipped.

Each finding has a tier (guard_tiers.py, E34): a hard stop always asks; tier 2 asks unless a pack's
or guard.local.toml's [[guard.allow]] covers it; tier 1 (your own branch pushed to origin, a draft
PR) runs with no prompt in balanced mode. The hook says "allow" only when every simple command in
the call is covered or harmless; otherwise it asks, or leaves the call to the tool's own prompts.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # guard_common sits beside this hook
import guard_common  # noqa: E402
import guard_tiers  # noqa: E402
from guard_tiers import HARD, TIER1  # noqa: E402

# Up to the end of the current simple command (don't match across ; && || |).
SAME_CMD = r"[^|;&\n]*"
# Verb not glued to a flag, value, or path (so `plan -destroy` and `-out=apply.tfplan` aren't verbs).
VERB = r"(?<![-\w=./])"
VERB_END = r"(?![\w.=/-])"
# git with optional global options before the subcommand: `git -C dir push`, `git -c k=v push`.
GIT = r"\bgit(?:\s+(?:-[Cc]\s+\S+|--[\w-]+(?:=\S+)?))*\s+"

# (rule id, pattern, reason). `brainrc guard stats` counts decisions by rule id.
RULES: list[tuple[str, str, str]] = [
    # git / GitHub
    ("git-push", GIT + r"push\b", "git push publishes commits"),
    ("git-reset-hard", GIT + r"reset\s+--hard\b", "git reset --hard discards local work"),
    ("git-clean", GIT + r"clean\s+-\w*f", "git clean -f deletes untracked files"),
    ("git-branch-delete", GIT + r"branch\s+-D\b", "git branch -D force-deletes a branch"),
    ("gh-pr", r"\bgh\s+pr\s+(create|merge|close|reopen|comment|edit|review|ready)\b", "changes a pull request"),
    ("gh-issue", r"\bgh\s+issue\s+(create|comment|edit|close|reopen|delete|transfer|lock)\b", "changes an issue"),
    ("gh-release", r"\bgh\s+release\s+(create|delete|edit|upload)\b", "changes a release"),
    ("gh-repo", r"\bgh\s+repo\s+(create|delete|edit|rename|archive)\b", "changes a repository"),
    ("gh-secret", r"\bgh\s+(secret|variable)\s+(set|delete)\b", "changes repository secrets or variables"),
    ("gh-workflow", r"\bgh\s+workflow\s+(run|enable|disable)\b", "triggers or changes CI workflows"),
    # publishing
    ("publish", r"\b(npm|pnpm|yarn|bun)\s+publish\b|\bcargo\s+publish\b|\btwine\s+upload\b|\bdocker\s+(push|login)\b",
     "publishes a package or image"),
    # Terraform family
    ("terraform-apply",
     rf"\b(terraform|tofu|terragrunt)\b{SAME_CMD}{VERB}(apply|destroy|import|force-unlock|taint|untaint){VERB_END}",
     "changes infrastructure or Terraform state"),
    ("terraform-state", rf"\b(terraform|tofu|terragrunt)\b{SAME_CMD}\bstate\s+(rm|mv|push|replace-provider)\b",
     "edits Terraform state"),
    ("terraform-workspace", rf"\b(terraform|tofu|terragrunt)\b{SAME_CMD}\bworkspace\s+delete\b",
     "deletes a Terraform workspace"),
    # GitOps controllers
    ("argocd-app", r"\bargocd\s+app\s+(sync|delete|rollback|set|terminate-op|patch|create|edit)\b",
     "changes an Argo CD application"),
    ("argocd-config", r"\bargocd\s+(cluster|repo|proj|account)\s+(add|rm|delete|create|set|update)\b",
     "changes Argo CD configuration"),
    ("flux", r"\bflux\s+(reconcile|suspend|resume|delete|create|bootstrap|install|uninstall)\b", "changes Flux state"),
    # AWS: reading secret values into context
    ("aws-secret-read", r"\baws\b" + SAME_CMD + r"\bsecretsmanager\s+get-secret-value\b", "reveals secret values"),
    ("aws-secret-read", r"\baws\b" + SAME_CMD + r"\bssm\s+get-parameters?\b" + SAME_CMD + r"--with-decryption",
     "reveals secret values"),
    # hosts (Proxmox and Talos rules: examples/pack-homelab)
    ("host-power", r"(^|[;&|]\s*|\bsudo\s+)(reboot|shutdown|poweroff|halt)\b", "reboots or powers off a host"),
]

KUBECTL_MUTATING = {
    "apply", "create", "delete", "patch", "edit", "replace", "scale", "drain", "cordon",
    "uncordon", "label", "annotate", "exec", "set", "expose", "run", "taint", "autoscale", "cp",
}
KUBECTL_READ = {"get", "describe", "logs", "diff", "top", "explain", "config", "version", "rollout",
                "api-resources", "api-versions", "auth", "port-forward", "wait", "events",
                "kustomize", "cluster-info", "debug", "plugin", "completion"}
KUBECTL_ROLLOUT_MUTATING = {"restart", "undo", "pause", "resume"}
HELM_MUTATING = {"install", "upgrade", "uninstall", "delete", "rollback"}
HELM_READ = {"template", "lint", "list", "ls", "status", "history", "get", "show", "search", "repo",
             "dependency", "dep", "package", "pull", "version", "env", "diff", "plugin", "verify"}
AWS_WRITE_VERB = re.compile(
    r"^(create|delete|put|update|modify|terminate|run|start|stop|reboot|attach|detach|associate|"
    r"disassociate|remove|add|register|deregister|set|tag|untag|invoke|publish|send|restore|revoke|"
    r"authorize|reset|enable|disable|import|copy|replace|cancel|deploy|execute|admin-|rotate|purge)"
)
AWS_S3_WRITE = {"cp", "mv", "rm", "sync", "mb", "rb"}
AWS_VALUE_FLAGS_BOOLEAN = {"--debug", "--no-cli-pager", "--no-paginate", "--no-verify-ssl",
                           "--no-sign-request", "--no-cli-auto-prompt"}
MIGRATION_TOOLS = {"migrate", "goose", "atlas", "alembic", "flyway", "dbmate", "sqlx"}
MIGRATION_VERBS = {"up", "down", "apply", "upgrade", "downgrade", "migrate", "redo", "reset",
                   "rollback", "drop", "force", "run"}
LOCAL_DB = re.compile(r"localhost|127\.0\.0\.1|\[::1\]|sqlite|:memory:|file:")
SQL_WRITE = re.compile(r"\b(DROP|TRUNCATE|DELETE|ALTER|UPDATE|INSERT|GRANT|REVOKE)\b", re.I)
GH_API_WRITE_FLAGS = {"-f", "-F", "--field", "--raw-field", "--input"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
SUBSHELL = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
MAX_DEPTH = 3  # nested sh -c / $(...) levels to unwrap

# MCP tools: `mcp__<server>__<tool>`. A tool name containing one of these words is a write.
MCP_WRITE_WORDS = {
    "create", "update", "delete", "remove", "edit", "add", "merge", "push", "send", "post",
    "publish", "transition", "fork", "schedule", "upload", "write", "set", "assign", "close",
    "reopen", "approve", "archive", "rename", "move", "cancel", "trigger", "invite", "reply",
}
# Servers whose writes stay on this machine.
MCP_LOCAL_SERVERS = ("memory", "sequential-thinking", "sequential_thinking", "context7")


def _tokens(command: str) -> list[str]:
    """Shell-ish tokens; operators split out even without spaces (`ls;kubectl delete ...`)."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:  # unbalanced quotes: fall back to whitespace split
        return command.split()


def _segments(tokens: list[str]) -> list[list[str]]:
    """Split a token list into simple commands on shell operators."""
    segments, current = [], []
    for tok in tokens:
        if tok and set(tok) <= set(";&|()"):
            segments.append(current)
            current = []
        else:
            current.append(tok)
    segments.append(current)
    return [s for s in segments if s]


def _inner_commands(command: str, segments: list[list[str]]) -> list[str]:
    """Command strings hidden inside `sh -c '...'`, `eval ...`, `$(...)`, and backticks."""
    inner = [a or b for a, b in SUBSHELL.findall(command)]
    for seg in segments:
        for i, tok in enumerate(seg):
            prog = _prog(tok)
            if prog in SHELLS:
                for j in range(i + 1, len(seg) - 1):
                    flag = seg[j]
                    if not flag.startswith("-") or flag == "--":
                        break
                    if "c" in flag.lstrip("-") and not flag.startswith("--"):
                        inner.append(seg[j + 1])
                        break
            elif prog == "eval":
                inner.append(" ".join(seg[i + 1:]))
    return inner


def _dry_run(seg: list[str]) -> bool:
    """`--dry-run`, `--dry-run=client|server`; `--dry-run=none` is a real run."""
    return any(t == "--dry-run" or (t.startswith("--dry-run=") and t.split("=", 1)[1] != "none")
               for t in seg)


def _words(segment: list[str], start: int) -> list[str]:
    return [t for t in segment[start:] if not t.startswith("-")]


def _subcommand(segment: list[str], start: int, known: set[str]) -> tuple[str | None, list[str]]:
    """First known subcommand after `start` (skips global flags and their values), plus what follows."""
    words = _words(segment, start)
    for n, word in enumerate(words):
        if word in known:
            return word, words[n + 1:]
    return None, []


def _prog(tok: str) -> str:
    return tok.rsplit("/", 1)[-1]


def _rm_recursive_force(seg: list[str], i: int) -> bool:
    recursive = force = False
    for flag in seg[i + 1:]:
        if not flag.startswith("-") or flag == "--":
            break
        short = not flag.startswith("--")
        if flag == "--recursive" or (short and set("rR") & set(flag)):
            recursive = True
        if flag == "--force" or (short and "f" in flag):
            force = True
    return recursive and force


def _gh_api_write(seg: list[str], i: int) -> bool:
    rest = seg[i + 2:]
    if "graphql" in _words(seg, i + 2)[:1]:
        # GraphQL always POSTs with -f; only mutations write. --input hides the body, so ask.
        return any(t == "--input" for t in rest) or any(re.search(r"\bmutation\b", t) for t in rest)
    for j, tok in enumerate(rest):
        if tok in GH_API_WRITE_FLAGS:
            return True
        method = None
        if tok in ("-X", "--method") and j + 1 < len(rest):
            method = rest[j + 1]
        elif tok.startswith("--method="):
            method = tok.split("=", 1)[1]
        elif tok.startswith("-X") and len(tok) > 2:
            method = tok[2:]
        if method and method.upper() != "GET":
            return True
    return False


def _aws_words(seg: list[str], i: int) -> list[str]:
    """The service and operation of `aws ...`, past global options and their values."""
    words, skip = [], False
    for tok in seg[i + 1:]:
        if skip:
            skip = False
            continue
        if tok.startswith("--"):
            skip = "=" not in tok and tok not in AWS_VALUE_FLAGS_BOOLEAN and not words
            continue
        words.append(tok)
        if len(words) == 2:
            break
    return words


def _aws_write(seg: list[str], i: int) -> bool:
    words = _aws_words(seg, i)
    if len(words) < 2:
        return False
    service, op = words
    if service == "s3":
        return op in AWS_S3_WRITE
    return bool(AWS_WRITE_VERB.match(op))


def _segment_reason(seg: list[str], raw: str) -> tuple[str, str, str] | None:
    """(rule id, reason, the words matched) for the first risky command in a simple command."""
    for i, tok in enumerate(seg):
        prog = _prog(tok)
        dry_run = _dry_run(seg)
        if prog == "rm" and _rm_recursive_force(seg, i):
            return "rm-rf", "rm -rf deletes files recursively", "rm -rf"
        if prog == "gh" and seg[i + 1:i + 2] == ["api"] and _gh_api_write(seg, i):
            return "gh-api-write", "gh api call that writes to GitHub", "gh api"
        if prog == "kubectl" and not dry_run:
            sub, rest = _subcommand(seg, i + 1, KUBECTL_MUTATING | KUBECTL_READ)
            if sub in KUBECTL_MUTATING or (sub == "rollout" and rest[:1] and rest[0] in KUBECTL_ROLLOUT_MUTATING):
                return "kubectl-write", f"kubectl {sub} changes cluster state", f"kubectl {sub}"
        if prog == "helm" and not dry_run:
            sub, _ = _subcommand(seg, i + 1, HELM_MUTATING | HELM_READ)
            if sub in HELM_MUTATING:
                return "helm-write", f"helm {sub} changes a release", f"helm {sub}"
        if prog == "aws" and _aws_write(seg, i):
            return "aws-write", "AWS CLI call that changes resources", "aws " + " ".join(_aws_words(seg, i))
        if prog in MIGRATION_TOOLS and set(_words(seg, i + 1)) & MIGRATION_VERBS and not LOCAL_DB.search(raw):
            verbs = [w for w in _words(seg, i + 1) if w in MIGRATION_VERBS][:1]
            return "db-migration", "runs database migrations against a non-local database", " ".join([prog, *verbs])
        if prog == "psql" and SQL_WRITE.search(raw) and not LOCAL_DB.search(raw):
            return "sql-write", "SQL that changes data or schema on a non-local database", \
                "psql " + SQL_WRITE.search(raw).group(0).upper()
    return None


def reason_for(command: str, depth: int = 0) -> str | None:
    """Why the guard asks about command, or None."""
    found = rule_for(command, depth)
    return found[1] if found else None


def rule_for(command: str, depth: int = 0) -> tuple[str, str, str] | None:
    """(rule id, reason, the words matched) for the first core rule command trips, or None."""
    for rule_id, pattern, reason in RULES:
        if (m := re.search(pattern, command)):
            return rule_id, reason, m.group(0)
    segments = _segments(_tokens(command))
    for seg in segments:
        found = _segment_reason(seg, " ".join(seg))
        if found:
            return found
    if depth < MAX_DEPTH:
        for inner in _inner_commands(command, segments):
            found = rule_for(inner, depth + 1)
            if found:
                return found
    return None


def mcp_reason(tool_name: str) -> str | None:
    """Ask before MCP tools that write to an outside system (create_pull_request, sendMessage, ...)."""
    parts = tool_name.split("__")
    if len(parts) < 3:
        return None
    server, tool = parts[1], parts[-1]
    if server.lower().endswith(MCP_LOCAL_SERVERS):
        return None
    words = {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", tool)}
    if words & MCP_WRITE_WORDS:
        return f"MCP tool {tool} writes to {server}"
    return None


# Pack rules (#141). The [scope] evaluator below is a copy of brainrc/scope.py, which this hook can't
# import (it runs without brainrc installed); tests/test_scope.py checks the two agree.
SCOPE_KEYS = ("remotes", "paths", "kube_contexts", "aws_profiles", "tickets")
TICKET = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]*-\d+)(?![0-9])")
REMOTE_URL = re.compile(r"^\s*url\s*=\s*(.+?)\s*$", re.I)
SECTION = re.compile(r"^\s*\[\s*([^\]\s\"]+)(?:\s+\"([^\"]*)\")?\s*\]")
# Commands that run another one, with their options that take a value (short letters, long names);
# timeout also takes a duration before the command.
WRAPPERS: dict[str, tuple[str, set[str]]] = {
    "sudo": ("ugChpUDRTrt", {"--user", "--group", "--chdir", "--host", "--prompt", "--other-user",
                             "--role", "--type", "--close-from", "--command-timeout"}),
    "doas": ("uC", set()),
    "env": ("uCS", {"--unset", "--chdir", "--split-string"}),
    "nice": ("n", {"--adjustment"}),
    "timeout": ("sk", {"--signal", "--kill-after"}),
    "time": ("fo", {"--format", "--output"}),
    "exec": ("a", set()),
    "command": ("", set()),
    "nohup": ("", set()),
}
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


settings_home = guard_common.settings_home
normalize_remote = guard_common.normalize_remote
_git_dir = guard_common.git_dir
_read = guard_common.read


def _scope_values(key: str, cwd: Path) -> list[str]:
    if key == "remotes":
        git_dir = _git_dir(cwd)
        if git_dir is None:
            return []
        common = _read(git_dir / "commondir").strip()
        config_dir = (Path(common) if os.path.isabs(common) else git_dir / common) if common else git_dir
        urls, in_remote = [], False
        for line in _read(config_dir / "config").splitlines():
            if (sec := SECTION.match(line)):
                in_remote = sec.group(1).lower() == "remote"
            elif in_remote and (u := REMOTE_URL.match(line)):
                urls.append(u.group(1).strip('"'))
        return [v for u in urls for v in dict.fromkeys((u, normalize_remote(u)))]
    if key == "paths":
        return [os.path.normcase(str(p)) for p in (cwd, *cwd.parents)]
    if key == "kube_contexts":
        files = [f for f in os.environ.get("KUBECONFIG", "").split(os.pathsep) if f] \
            or [str(Path.home() / ".kube" / "config")]
        for f in files:
            for line in _read(Path(os.path.expanduser(f))).splitlines():
                if line.startswith("current-context:"):
                    value = line.split(":", 1)[1].split(" #", 1)[0].strip().strip("'\"")
                    if value:
                        return [value]
        return []
    if key == "aws_profiles":
        return [os.environ.get("AWS_PROFILE") or os.environ.get("AWS_DEFAULT_PROFILE") or "default"]
    if key == "tickets":
        git_dir = _git_dir(cwd)
        head = _read(git_dir / "HEAD").strip() if git_dir else ""
        branch = head[len("ref: refs/heads/"):] if head.startswith("ref: refs/heads/") else ""
        return list(dict.fromkeys(t.upper() for t in TICKET.findall(branch)))
    return []


def _scope_pattern(key: str, glob: str) -> str:
    if key == "paths":
        return os.path.normcase(os.path.normpath(os.path.expandvars(os.path.expanduser(glob))))
    return glob.lower() if key == "remotes" else glob.upper() if key == "tickets" else glob


def scope_applies(scope, cwd: Path, cache: dict) -> bool:
    """True when scope names no globs, or one of them matches where the command runs."""
    if not isinstance(scope, dict) or not any(scope.get(k) for k in SCOPE_KEYS):
        return True
    for key in SCOPE_KEYS:
        globs = scope.get(key)
        for glob in globs if isinstance(globs, list) else []:
            if key not in cache:
                cache[key] = _scope_values(key, cwd)
            pat = _scope_pattern(key, str(glob))
            if any(fnmatch.fnmatchcase(v.lower() if key == "remotes" else v, pat) for v in cache[key]):
                return True
    return False


def _command_run(seg: list[str]) -> list[str]:
    """The command a simple command runs, from its program on: past VAR=value prefixes and
    wrappers such as sudo, env or timeout, with their options and values (`sudo -u deploy x`,
    `timeout 60 x`). `env -S 'x y'` runs the split string."""
    i = 0
    while i < len(seg):
        tok = seg[i]
        if ASSIGNMENT.match(tok):
            i += 1
            continue
        wrapper = WRAPPERS.get(_prog(tok))
        if wrapper is None:
            return seg[i:]
        letters, long_opts = wrapper
        i += 1
        while i < len(seg) and seg[i].startswith("-") and seg[i] != "-":
            opt = seg[i]
            i += 1
            if opt == "--":
                break
            if opt.startswith("--"):
                name, inline = opt.split("=", 1)[0], "=" in opt
                value = opt.split("=", 1)[1] if inline else (seg[i] if i < len(seg) else "")
                if name in long_opts and not inline:
                    i += 1
                if name == "--split-string" and _prog(tok) == "env":
                    return _split(value) + seg[i:]
                continue
            k = next((n for n, c in enumerate(opt[1:], 1) if c in letters), None)
            if k is not None:  # e.g. -u deploy, -udeploy, -Eu deploy
                value = opt[k + 1:] or (seg[i] if i < len(seg) else "")
                if not opt[k + 1:]:
                    i += 1
                if opt[k] == "S" and _prog(tok) == "env":
                    return _split(value) + seg[i:]
        if _prog(tok) == "timeout" and i < len(seg):
            i += 1  # the duration
    return []


def _split(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def rule_matches(words: list[str], seg: list[str]) -> bool:
    """The program is words[0] (by name, any directory), and the rest follow it in order, each a glob."""
    run = _command_run(seg)
    if not run or not words or not fnmatch.fnmatchcase(_prog(run[0]), _prog(words[0])):
        return False
    rest = iter(run[1:])
    return all(any(fnmatch.fnmatchcase(tok, w) for tok in rest) for w in words[1:])


def _all_segments(command: str, depth: int = 0):
    """Each simple command, then those hidden in sh -c, eval, $(...) and backticks, MAX_DEPTH deep."""
    segments = _segments(_tokens(command))
    yield from segments
    if depth < MAX_DEPTH:
        for inner in _inner_commands(command, segments):
            yield from _all_segments(inner, depth + 1)


def tool_matches(tool_name: str, glob: str) -> bool:
    """An MCP tool rule's glob against a tool's full name. Codex names a server's tools with `-`
    turned into `_` (mcp__acme_jira__…), so a rule written as Claude Code names them
    (mcp__acme-jira__…) must match either way."""
    return fnmatch.fnmatchcase(tool_name, glob) or fnmatch.fnmatchcase(
        tool_name.replace("-", "_"), glob.replace("-", "_"))


def pack_rule(tool_name: str, command: str, rules: list[dict], cwd) -> dict:
    """{"deny": (pack, reason, words), "ask": ...} for the first rule of each kind that matches this
    call where it runs, words being the rule's own (its match or tool); {} when none does."""
    if tool_name == "Bash":
        segments = list(_all_segments(command))
        hits = [r for r in rules if isinstance(r.get("match"), list) and r["match"]
                and any(rule_matches([str(w) for w in r["match"]], seg) for seg in segments)]
    else:
        hits = [r for r in rules if isinstance(r.get("tool"), str) and tool_matches(tool_name, r["tool"])]
    found, cache = {}, {}
    where = Path(os.path.abspath(str(cwd))) if cwd else Path.cwd()
    for rule in hits:
        action = rule["action"]
        if action not in found and scope_applies(rule.get("scope"), where, cache):
            words = " ".join(map(str, rule["match"])) if isinstance(rule.get("match"), list) else str(rule.get("tool"))
            found[action] = (str(rule.get("pack", "a")), str(rule.get("reason", "a pack guard rule")), words)
    return found


# Commands that change nothing outside the working tree: a command made only of these, allowed or
# tier 1 steps may run with no prompt (`cd repo && git add -A && git commit -m x && git push`).
INERT = {"cd", "pushd", "popd", "pwd", "true", "echo", "printf", "sleep", "test"}
INERT_GIT = {"status", "add", "commit", "fetch", "log", "diff", "show", "rev-parse"}


class Finding:
    """One risky step: its rule, why, the words matched, its tier and its simple command (None when
    the guard can't tell which command it is in, which never counts as covered)."""
    def __init__(self, rule: str, reason: str, words: str, tier: str, seg: list[str] | None):
        self.rule, self.reason, self.words, self.tier, self.seg = rule, reason, words, tier, seg


def _classify(rule_id: str, reason: str, words: str, seg: list[str], cwd: Path | None) -> Finding:
    run = _command_run(seg)
    if rule_id in ("git-push", "gh-pr"):
        if rule_id == "gh-pr":
            level, why = guard_tiers.gh_pr(run)
        elif cwd is None:
            level, why = guard_tiers.TIER2, "git push after a cd the guard can't follow"
        else:
            level, why = guard_tiers.push(run, cwd)
        if level == TIER1 and (run != seg or _inner_commands(" ".join(seg), [seg])):
            level, why = guard_tiers.TIER2, why + ", run through another command"
        return Finding(rule_id, f"{reason} ({why})", words, level, seg)
    return Finding(rule_id, reason, words, guard_tiers.tier(rule_id), seg)


def _wheres(command: str, segments: list[list[str]], cwd: Path) -> list[Path | None]:
    """The directory each simple command runs in, following `cd dir` before it; None after a cd the
    guard can't follow (no argument, `cd -`, a variable, pushd and popd, or one inside parentheses)."""
    found, here = [], cwd
    for seg in segments:
        found.append(here)
        if seg and _prog(seg[0]) in ("cd", "pushd", "popd"):
            args = [a for a in seg[1:] if not a.startswith("-")]
            plain = _prog(seg[0]) == "cd" and len(args) == 1 and "$" not in args[0] and not set("()") & set(command)
            here = here / os.path.expanduser(args[0]) if plain and here is not None else None
    return found


def findings(command: str, cwd: Path, depth: int = 0) -> list[Finding]:
    """Every risky step in command, each tied to its simple command. A core rule that matches the
    command more often than its simple commands account for adds a hard stop, so nothing the
    splitting missed is ever covered."""
    found: list[Finding] = []
    segments = _segments(_tokens(command))
    wheres = _wheres(command, segments, cwd)
    for rule_id, pattern, reason in RULES:
        seen = 0
        for seg, where in zip(segments, wheres):
            for m in re.finditer(pattern, " ".join(seg)):
                seen += 1
                found.append(_classify(rule_id, reason, m.group(0), seg, where))
        hits = list(re.finditer(pattern, command))
        if len(hits) > seen:
            found.append(Finding(rule_id, reason, hits[0].group(0), HARD, None))
    for seg in segments:
        if (hit := _segment_reason(seg, " ".join(seg))):
            found.append(Finding(*hit, guard_tiers.tier(hit[0]), seg))
    if depth < MAX_DEPTH:
        for inner in _inner_commands(command, segments):
            found += findings(inner, cwd, depth + 1)
    return found


def _plain(seg: list[str]) -> bool:
    """A simple command run as written: no VAR=value, wrapper or inner shell."""
    return bool(seg) and _command_run(seg) == seg and not _inner_commands(" ".join(seg), [seg])


def _allowed_by(seg, allows: list[dict], where: Path, cache: dict) -> dict | None:
    if seg is None or not _plain(seg):
        return None
    return next((r for r in allows if isinstance(r.get("match"), list) and r["match"]
                 and rule_matches([str(w) for w in r["match"]], seg)
                 and scope_applies(r.get("scope"), where, cache)), None)


def _inert(seg: list[str]) -> bool:
    if not _plain(seg):
        return False
    if _prog(seg[0]) in INERT:
        return True
    parsed = guard_tiers.git_args(seg)
    return bool(parsed and parsed[0] and parsed[2] and parsed[0][0] in INERT_GIT)


def assess_bash(command: str, conf: dict, cwd: Path) -> tuple[str, str, str, str] | None:
    """(decision, rule, words, message) for a shell command, or None for no opinion. Order: a pack's
    deny, a hard stop, a pack's ask, a step no allow covers, then allow when every simple command
    is allowed, tier 1 or inert."""
    rules = conf["rules"]
    found = pack_rule("Bash", command, rules, cwd) if rules else {}
    if "deny" in found:
        pack, reason, words = found["deny"]
        return "deny", f"pack:{pack}", words, f"brainrc guard ({pack} pack): {reason}. The {pack} pack doesn't allow this."
    plain = guard_tiers.plain_command(command)
    items = findings(plain if plain is not None else command, cwd)
    ask = lambda f: ("ask", f.rule, f.words, f"brainrc guard: {f.reason}. Confirm this is approved.")  # noqa: E731
    if (hard := next((f for f in items if f.tier == HARD), None)):
        return ask(hard)
    if "ask" in found:
        pack, why, words = found["ask"]
        return "ask", f"pack:{pack}", words, f"brainrc guard: {why} ({pack} pack). Confirm this is approved."
    strict = conf["mode"] == "strict"
    allows = [] if strict else [r for r in rules if r.get("action") == "allow"]
    where, cache = Path(os.path.abspath(str(cwd))), {}
    for f in items:
        if not ((f.tier == TIER1 and not strict) or _allowed_by(f.seg, allows, where, cache)):
            return ask(f)
    if strict or plain is None:
        return None
    risky = [f.seg for f in items]
    allowed = None
    for seg in _segments(_tokens(plain)):
        rule = _allowed_by(seg, allows, where, cache)
        if not (rule or seg in risky or _inert(seg)):
            return None
        allowed = allowed or rule
    if items:
        f = items[0]
        return "allow", f.rule, f.words, f"brainrc guard: {f.reason}, allowed ({conf['mode']} mode)."
    if allowed:
        pack = str(allowed.get("pack", "a"))
        return "allow", f"allow:{pack}", " ".join(map(str, allowed["match"])), \
            f"brainrc guard: allowed by the {pack} rules ({allowed.get('reason', '')})."
    return None


def assess_mcp(tool_name: str, conf: dict, cwd: Path) -> tuple[str, str, str, str] | None:
    rules = conf["rules"]
    found = pack_rule(tool_name, "", rules, cwd) if rules else {}
    if "deny" in found:
        pack, reason, words = found["deny"]
        return "deny", f"pack:{pack}", words, f"brainrc guard ({pack} pack): {reason}. The {pack} pack doesn't allow this."
    if "ask" in found:
        pack, why, words = found["ask"]
        why = mcp_reason(tool_name) or f"{why} ({pack} pack)"
        return "ask", f"pack:{pack}", words, f"brainrc guard: {why}. Confirm this is approved."
    why = mcp_reason(tool_name)
    allowed = found.get("allow") if conf["mode"] != "strict" else None
    if allowed:
        pack, reason, words = allowed
        return "allow", f"allow:{pack}", words, f"brainrc guard: allowed by the {pack} rules ({reason})."
    if why:
        return "ask", "mcp-write", tool_name, f"brainrc guard: {why}. Confirm this is approved."
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0  # malformed payload: defer to the harness's normal permission flow
    if not isinstance(payload, dict):
        return 0
    tool_name = str(payload.get("tool_name", ""))
    tool_input = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    if tool_name != "Bash" and not tool_name.startswith("mcp__"):
        return 0
    conf = guard_common.settings()
    cwd = Path(os.path.abspath(str(payload["cwd"]))) if payload.get("cwd") else Path.cwd()
    if tool_name == "Bash":
        result = assess_bash(str(tool_input.get("command", "")), conf, cwd)
    else:
        result = assess_mcp(tool_name, conf, cwd)
    if result is None:
        return 0
    decision, rule, words, message = result
    guard_common.log(decision, rule, words, cwd, conf["log"])
    return _decide(decision, message)


def _decide(decision: str, reason: str) -> int:
    json.dump({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
        }
    }, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
