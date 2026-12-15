#!/usr/bin/env python3
"""Claude Code PreToolUse hook for Read/Write/Edit/MultiEdit/Grep/Bash: keep secrets out of
files and context.

- Writing or editing content that looks like a credential → deny.
- Writing or editing a secret file (.env, .envrc, credential files) → deny
  (.env example/sample/template/dist files are allowed).
- Reading or grepping a secret file, with the Read/Grep tools or a Bash command that names one
  → ask.
- Any of these that names the gate key or used list in the settings home (guard_gate.py, #412),
  the settings home itself in Bash or Grep, or a folder above it that Grep or a command walks
  → deny, so the agent can't sign its own approval.
- Writing guard-rules.json or guard.local.toml, with an edit tool or a Bash command that names one
  and isn't a plain read (#414) → deny, so the agent can't loosen its own guard.
Matched secret values are never echoed back; only the pattern name is reported.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import sys
from pathlib import Path, PurePath

sys.path.insert(0, str(Path(__file__).resolve().parent))  # guard_common sits beside this hook
import guard_common  # noqa: E402

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AWS access key id", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("AWS secret access key",
     re.compile(r"(?i)aws_?secret_?access_?key[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+])")),
    ("GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}\b")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI-style API key", re.compile(r"\bsk-(proj-)?[A-Za-z0-9_-]{32,}")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Stripe live key", re.compile(r"\b[rs]k_live_[0-9A-Za-z]{24,}\b")),
    ("private key", re.compile("-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")),
]

ENV_OK_SUFFIXES = (".example", ".sample", ".template", ".dist")
# Credential files matched by their last path parts.
SECRET_FILES = {(".envrc",), (".netrc",), (".aws", "credentials"), (".docker", "config.json"),
                (".kube", "config"), (".pgpass",), (".npmrc",), (".pypirc",)}


GATE_FILES = ("gate.key", "gate-used.json")  # guard_gate.py's key and used list
GATE_REASON = "the guard's gate key and used list stay out of tool calls; brainrc gate approve writes them"


def _full(path: str, cwd: str | None) -> Path:
    """path with ~ and $VARS expanded, a relative one read from the call's cwd (#455): the hook's
    own folder is wherever the harness started it."""
    full = Path(os.path.expandvars(os.path.expanduser(path)))
    return Path(cwd) / full if cwd and not full.is_absolute() else full


def _is_home(path: str, cwd: str | None = None) -> bool:
    try:
        return _full(path, cwd).resolve() == guard_common.settings_home().resolve()
    except (OSError, RuntimeError, ValueError):
        return False


def _above_home(path: str, cwd: str | None = None) -> bool:
    """path is a folder above the settings home, so walking it reaches the gate files."""
    try:
        home = guard_common.settings_home().resolve()
        return _full(path, cwd).resolve() in home.parents
    except (OSError, RuntimeError, ValueError):
        return False


def _glob_reaches_gate(pattern: str, cwd: str | None = None) -> str | None:
    """The gate file a glob could expand to, wherever it starts (`~/.config/*/gat*`)."""
    if not set(pattern) & set("*?["):
        return None
    try:
        home = guard_common.settings_home().resolve()
        full = os.path.normpath(os.path.abspath(_full(pattern, cwd)))
    except (OSError, RuntimeError, ValueError):
        return None
    return next((n for n in GATE_FILES if fnmatch.fnmatch(str(home / n), full)), None)


def gate_file(path: str, home_too: bool = False, cwd: str | None = None) -> str | None:
    """The gate file path names: by name, by a glob that could expand to one or one naming "gate"
    in the settings home, or (home_too) the settings home itself."""
    path = path.strip("\"'")
    if not path:
        return None
    parent, _, base = path.replace("\\", "/").rpartition("/")  # either slash, as on Windows
    for name in GATE_FILES:
        if base == name:
            return name
        if set(base) & set("*?[") and fnmatch.fnmatchcase(name, base) \
                and ("gate" in base or _is_home(parent or ".", cwd)):
            return name
    if (name := _glob_reaches_gate(path, cwd)):
        return name
    return "settings home" if home_too and _is_home(path, cwd) else None


# Programs that walk the folders they're given, and short flags that make others do it (-r, -R).
WALKERS = {"rg", "ag", "ack", "find", "fd", "tar", "bsdtar", "zip", "7z", "rsync", "cpio", "scp", "xargs"}


def _walks(tokens: list[str]) -> bool:
    progs = {PurePath(t.replace("\\", "/")).name for t in tokens}
    flags = [t for t in tokens if t.startswith("-") and not t.startswith("--")]
    return bool(progs & WALKERS) or any(set(f[1:]) & set("rR") for f in flags) \
        or any(t in ("--recursive", "--dereference-recursive", "--archive") for t in tokens) \
        or any(t in ("recurse", "-drecurse") or t.endswith("=recurse") for t in tokens) \
        or ("cp" in progs and any("a" in f[1:] for f in flags))


def bash_gate_file(command: str, cwd: str | None = None) -> str | None:
    """Read both ways: a POSIX split drops the backslashes of a bare Windows path. A folder above
    the settings home counts when the command walks it or holds a glob that could match a gate file."""
    tokens = command.split()
    for posix in (True, False):
        try:
            tokens += shlex.split(command, posix=posix)
        except ValueError:
            pass
    candidates = [c.strip("\"'") for tok in tokens for c in re.split(r"[=<>]", tok)]
    for cand in candidates:
        if (found := gate_file(cand, home_too=True, cwd=cwd)):
            return found
    if any(c and not c.startswith("-") and _above_home(c, cwd) for c in candidates):
        globs = [c for c in candidates if set(c) & set("*?[")]
        if _walks(tokens) or any(fnmatch.fnmatch(n, c.replace("\\", "/").rpartition("/")[2])
                                 for c in globs for n in GATE_FILES):
            return "a folder above the settings home"
    return None


def grep_gate_file(tool_input: dict, cwd: str | None = None) -> str | None:
    """Grep walks its path (here when none is given), so a folder above the settings home counts."""
    path, glob = str(tool_input.get("path", "") or ""), str(tool_input.get("glob", "") or "")
    if (name := next((n for t in (path, glob) if (n := gate_file(t, home_too=True, cwd=cwd))), None)):
        return name
    if glob and not os.path.isabs(glob) and (name := _glob_reaches_gate(os.path.join(path or ".", glob), cwd)):
        return name
    base = glob.replace("\\", "/").rpartition("/")[2]
    # `*.md` reads no gate file; fnmatch can't judge braces or a leading `!` (`*.{key,json}`, `!*.md`).
    reaches = not glob or bool(set(glob) & set("{}")) or glob.startswith("!") \
        or any(fnmatch.fnmatch(n, base) for n in GATE_FILES)
    return "a folder above the settings home" if reaches and _above_home(path or ".", cwd) else None


CONFIG_FILES = ("guard-rules.json", "guard.local.toml")  # the guard's own settings (#414)
CONFIG_REASON = ("the guard's settings change only by a person: `brainrc guard mode`, or editing "
                 "guard.local.toml yourself and running apply")
# Programs that only read a file they're given, so naming a config file with one is fine.
READERS = {"cat", "head", "tail", "less", "more", "grep", "rg", "jq", "wc", "diff", "ls", "stat", "file"}


def config_file(path: str) -> str | None:
    name = PurePath(path.strip("\"'")).name
    return name if name in CONFIG_FILES else None


def config_glob(word: str, cwd: str | None = None) -> str | None:
    """The config file a glob could expand to, only when it can reach the settings home:
    `$BRAINRC_HOME/guard-rules.js*`, `~/.config/*/guard*`, or `guard*` run inside it. A glob
    elsewhere (`overrides/claude/hooks/guard*`) reaches no config file (#451 review)."""
    pattern = word.strip("\"'").replace("\\", "/")
    if not set(pattern) & set("*?["):
        return None
    parent, _, base = pattern.rpartition("/")
    if re.fullmatch(r"\$\{?BRAINRC_HOME\}?", parent):  # the variable, though the hook's env lacks it
        return next((n for n in CONFIG_FILES if fnmatch.fnmatchcase(n, base)), None)
    try:
        home = guard_common.settings_home().resolve()
        full = os.path.normpath(os.path.abspath(_full(pattern, cwd)))
    except (OSError, RuntimeError, ValueError):
        return None
    return next((n for n in CONFIG_FILES if fnmatch.fnmatch(str(home / n), full)), None)


# A path to a config file anywhere in a command, quoted inside code too (python3 -c 'open(".../x")').
CONFIG_PATH = re.compile(r"[/\\~](guard-rules\.json|guard\.local\.toml)(?![\w.-])")


def bash_config_write(command: str, cwd: str | None = None) -> str | None:
    """The guard config file a command may write: it names one, by a path anywhere or as a word of
    its own before any heredoc, and redirects output or runs anything but a plain reader (`cat`,
    `jq`, ...). Prose that mentions a file's name (a commit message, a doc's text) isn't a path."""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        tokens = command.split()
    head = command.split("<<", 1)[0]
    try:
        words = shlex.split(head)
    except ValueError:
        words = head.split()
    found = CONFIG_PATH.search(command)
    named = found.group(1) if found else next((n for w in words for c in re.split(r"[=<>]", w)
                                               if (n := config_file(c) or config_glob(c, cwd))), None)
    if named is None:
        return None
    if any(set(tok) & set(">") for tok in tokens):
        return named
    starts = [0] + [i + 1 for i, tok in enumerate(tokens) if tok in (";", "&&", "||", "|", "&", "(", ")")]
    progs = [PurePath(tokens[i]).name for i in starts if i < len(tokens) and tokens[i] not in (";", "&&", "||", "|", "&", "(", ")")]
    return None if progs and all(prog in READERS for prog in progs) else named


def is_env_file(path: str) -> bool:
    name = PurePath(path).name
    return (name == ".env" or name.startswith(".env.")) and not name.endswith(ENV_OK_SUFFIXES)


def is_secret_file(path: str) -> bool:
    if is_env_file(path):
        return True
    parts = PurePath(path.strip("\"'")).parts
    return any(tuple(parts[-len(tail):]) == tail for tail in SECRET_FILES if len(parts) >= len(tail))


def secret_tail(path: str) -> str | None:
    """The part of path that makes it a secret file (`.env`, `.aws/credentials`), for the log."""
    if is_env_file(path):
        return ".env"
    parts = PurePath(path.strip("\"'")).parts
    for tail in SECRET_FILES:
        if len(parts) >= len(tail) and tuple(parts[-len(tail):]) == tail:
            return "/".join(tail)
    return None


def bash_secret_file(command: str) -> str | None:
    """The secret file a command names (its tail, for the log), or None."""
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        tokens = command.split()
    for tok in tokens:
        # `--env-file=.env`, `<.env`, `source .env`: check the path part of each token.
        for candidate in re.split(r"[=<>]", tok):
            if candidate and is_secret_file(candidate):
                return secret_tail(candidate) or "a secret file"
    return None


def bash_names_secret_file(command: str) -> bool:
    return bash_secret_file(command) is not None


def written_text(tool: str, tool_input: dict) -> str:
    if tool == "Write":
        return str(tool_input.get("content", ""))
    if tool == "Edit":
        return str(tool_input.get("new_string", ""))
    if tool == "MultiEdit":
        return "\n".join(str(e.get("new_string", "")) for e in tool_input.get("edits", []))
    return ""


def decide(tool: str, tool_input: dict, cwd: str | None = None) -> tuple[str, str, str, str] | None:
    """(decision, reason, rule id, the words matched) or None. The words are a file's tail or a
    pattern's name, never the content or the secret. cwd: the call's folder, for relative paths."""
    path = str(tool_input.get("file_path", ""))
    if tool in ("Read", "Write", "Edit", "MultiEdit") and (name := gate_file(path, cwd=cwd)):
        return "deny", GATE_REASON, "gate-file", name
    if tool == "Grep" and (name := grep_gate_file(tool_input, cwd)):
        return "deny", GATE_REASON, "gate-file", name
    if tool == "Bash" and (name := bash_gate_file(str(tool_input.get("command", "")), cwd)):
        return "deny", GATE_REASON, "gate-file", name
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit") and (name := config_file(path)):
        return "deny", CONFIG_REASON, "guard-config", name
    if tool == "Bash" and (name := bash_config_write(str(tool_input.get("command", "")), cwd)):
        return "deny", CONFIG_REASON, "guard-config", name
    if tool == "Read":
        if is_secret_file(path):
            return "ask", "reading a secret file may expose credentials", "secret-file-read", secret_tail(path) or ""
        return None
    if tool == "Grep":
        targets = (str(tool_input.get("path", "")), str(tool_input.get("glob", "")))
        if any(t and (is_secret_file(t) or t.lstrip("*/").startswith(".env")) for t in targets):
            return "ask", "searching a secret file may expose credentials", "secret-file-grep", ".env"
        return None
    if tool == "Bash":
        if (tail := bash_secret_file(str(tool_input.get("command", "")))):
            return "ask", "this command touches a secret file and may expose credentials", "secret-file-bash", tail
        return None
    if tool not in ("Write", "Edit", "MultiEdit"):
        return None
    if is_secret_file(path):
        return "deny", "writing secret files is blocked; use an .env.example with placeholder values", \
            "secret-file-write", secret_tail(path) or ""
    text = written_text(tool, tool_input)
    for name, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            return "deny", f"content looks like a {name}; reference it via an environment variable instead", \
                "secret-content", name
    return None


def evaluate(payload: object) -> tuple[str, str] | None:
    """(decision, reason) for a PreToolUse payload, logged, or None for no opinion. guard_bridge
    calls this in its own process for the other harnesses (#430)."""
    if not isinstance(payload, dict):
        return None
    call_cwd = str(payload["cwd"]) if isinstance(payload.get("cwd"), str) and payload["cwd"] else None
    result = decide(str(payload.get("tool_name", "")), payload.get("tool_input", {}) or {}, call_cwd)
    if not result:
        return None
    decision, reason, rule, words = result
    cwd = Path(os.path.abspath(str(payload["cwd"]))) if payload.get("cwd") else Path.cwd()
    guard_common.log(decision, rule, words, cwd, guard_common.settings()["log"])
    return decision, f"brainrc guard: {reason}."


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    found = evaluate(payload)
    if found:
        json.dump({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": found[0],
                "permissionDecisionReason": found[1],
            }
        }, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
