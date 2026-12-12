"""What core's guard hooks share (E34, #407): the settings home, the settings `brainrc apply` renders
into guard-rules.json, git config reads, and the decision log.

The hooks run without brainrc installed, so this module is stdlib only and never imports brainrc.
The log (#408) records each decision a guard makes: when, which harness, which rule, the decision,
the repository, and the words the rule matched, never the whole command, a file's contents or a
secret. `guard.log = false` in guard.local.toml turns it off; `brainrc guard stats` reads it.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

LOG_FILE = "guard-log.jsonl"
LOG_MAX_BYTES = 1_000_000  # then it moves to guard-log.jsonl.1, replacing the one before
MODES = ("strict", "balanced", "trusted")
DEFAULT_MODE = "balanced"
FRAGMENT_WORDS = 6
WORD = re.compile(r"^[A-Za-z0-9_.:+@*-]{1,40}$")
# Prefixes of credentials the secrets guard knows, so a fragment never carries one even when short.
SECRET_PREFIX = re.compile(r"^(gh[pousr]_|github_pat_|glpat-|sk-|xox[abposr]-|AKIA|ASIA|AIza|[rs]k_live_|eyJ)")
SECTION = re.compile(r"^\s*\[\s*([^\]\s\"]+)(?:\s+\"([^\"]*)\")?\s*\]")
KEY_VALUE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9-]*)\s*=\s*(.*?)\s*$")


def settings_home() -> Path:
    """brainrc's settings home: $BRAINRC_HOME, $XDG_CONFIG_HOME/brainrc (absolute), ~/.config/brainrc."""
    if os.environ.get("BRAINRC_HOME"):
        return Path(os.path.expandvars(os.path.expanduser(os.environ["BRAINRC_HOME"])))
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    return Path(xdg) / "brainrc" if os.path.isabs(xdg) else Path.home() / ".config" / "brainrc"


def settings() -> dict:
    """guard-rules.json as {"mode", "log", "rules"}. No file: the defaults (balanced, logging on, no
    rules). A file that can't be read or parsed: strict, so a broken file never lets more through."""
    path = settings_home() / "guard-rules.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"mode": DEFAULT_MODE, "log": True, "rules": []}
    except (OSError, ValueError):
        return {"mode": "strict", "log": True, "rules": []}
    data = data if isinstance(data, dict) else {}
    rules = data.get("rules") if isinstance(data.get("rules"), list) else []
    mode = data.get("mode") if data.get("mode") in MODES else DEFAULT_MODE
    return {"mode": mode, "log": data.get("log") is not False,
            "rules": [r for r in rules if isinstance(r, dict) and r.get("action") in ("deny", "ask", "allow")]}


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def git_dir(start: Path) -> Path | None:
    """The .git directory for start (a worktree's .git file followed), else None."""
    for d in (start, *start.parents):
        dot = d / ".git"
        if dot.is_dir():
            return dot
        if dot.is_file():
            text = read(dot).strip()
            if text.startswith("gitdir:"):
                g = Path(text[7:].strip())
                return g if g.is_absolute() else d / g
            return None
    return None


def common_dir(gdir: Path) -> Path:
    """Where a worktree's shared config and refs live."""
    common = read(gdir / "commondir").strip()
    return (Path(common) if os.path.isabs(common) else gdir / common) if common else gdir


def git_config(gdir: Path) -> dict[tuple[str, str], dict[str, str]]:
    """The repository's .git/config as {(section, subsection): {key: value}}, keys lowercased."""
    found: dict[tuple[str, str], dict[str, str]] = {}
    current = None
    for line in read(common_dir(gdir) / "config").splitlines():
        if (sec := SECTION.match(line)):
            current = found.setdefault((sec.group(1).lower(), sec.group(2) or ""), {})
        elif current is not None and (kv := KEY_VALUE.match(line)):
            current[kv.group(1).lower()] = kv.group(2).strip('"')
    return found


def normalize_remote(url: str) -> str:
    url = url.strip()
    m = re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://(?:[^/@]*@)?([^/:]+)(?::\d+)?/?(.*)$", url)
    if m:
        host, path = m.groups()
    elif (m := re.match(r"^(?:[^@/]+@)?([^/:]+):(.*)$", url)):
        host, path = m.groups()
    else:
        return url.lower()
    path = path.strip("/")
    path = path[:-4] if path.endswith(".git") else path
    return f"{host}/{path}".lower().rstrip("/")


def repo_of(cwd: Path) -> str | None:
    """origin's host/owner/name for the log (no user name or token: normalize_remote drops them)."""
    gdir = git_dir(cwd)
    if gdir is None:
        return None
    url = git_config(gdir).get(("remote", "origin"), {}).get("url")
    return normalize_remote(url) if url else None


def fragment(text: str) -> str:
    """The words a rule matched, made safe to keep: plain words only, at most FRAGMENT_WORDS, and
    none that looks like a credential, a path, an assignment or a long opaque value."""
    kept = []
    for word in text.split():
        long_opaque = len(word) >= 20 and re.search(r"\d", word) and re.search(r"[A-Za-z]", word)
        if WORD.match(word) and not long_opaque and not SECRET_PREFIX.match(word):
            kept.append(word)
        elif kept and kept[-1] != "…":
            kept.append("…")
        if len(kept) >= FRAGMENT_WORDS:
            break
    return " ".join(kept)


def log_off() -> bool:
    return os.environ.get("BRAINRC_GUARD_LOG", "").strip().lower() in ("0", "off", "false", "no")


def log(decision: str, rule: str, matched: str, cwd: Path | None, enabled: bool = True) -> None:
    """Append one decision to guard-log.jsonl. Never raises: a log that can't be written is skipped."""
    if not enabled or log_off():
        return
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "harness": os.environ.get("BRAINRC_GUARD_HARNESS") or "claude",
             "rule": rule, "decision": decision, "repo": repo_of(cwd) if cwd else None,
             "match": fragment(matched)}
    path = settings_home() / LOG_FILE
    try:
        if path.stat().st_size > LOG_MAX_BYTES:
            os.replace(path, path.with_name(LOG_FILE + ".1"))
    except OSError:
        pass
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass
