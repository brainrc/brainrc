"""What core's guard hooks share (E34, #407): the settings home, the wrappers a command runs through, the settings `brainrc apply` renders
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
import shlex
import time
from pathlib import Path


class LazyPattern:
    """A regular expression compiled the first time it's used (#430). A hook is a new Python for
    every tool call, and compiling every pattern the guards hold was most of a call's time, though a
    call uses only a few of them. Reads like the re.Pattern it stands for, attribute by attribute
    (P.search(s), P.pattern), but isn't one: re.search(P, s) and isinstance(P, re.Pattern) don't
    work with it."""

    __slots__ = ("_args", "_compiled")

    def __init__(self, pattern: str, flags: int = 0):
        self._args, self._compiled = (pattern, flags), None

    def __getattr__(self, name: str):
        if self._compiled is None:
            self._compiled = re.compile(*self._args)
        return getattr(self._compiled, name)


def lazy_compile(pattern: str, flags: int = 0) -> re.Pattern[str]:
    """A LazyPattern, typed as the re.Pattern it stands in for (see LazyPattern for the limits)."""
    return LazyPattern(pattern, flags)  # type: ignore[return-value]  # a LazyPattern answers every Pattern attribute


LOG_FILE = "guard-log.jsonl"
LOG_MAX_BYTES = 1_000_000  # then it moves to guard-log.jsonl.1, replacing the one before
MODES = ("strict", "balanced", "trusted")
DEFAULT_MODE = "balanced"
FRAGMENT_WORDS = 6
WORD = lazy_compile(r"^[A-Za-z0-9_.:+@*-]{1,40}$")
# Prefixes of credentials the secrets guard knows, so a fragment never carries one even when short.
SECRET_PREFIX = lazy_compile(r"^(gh[pousr]_|github_pat_|glpat-|sk-|xox[abposr]-|AKIA|ASIA|AIza|[rs]k_live_|eyJ)")
SECTION = lazy_compile(r"^\s*\[\s*([^\]\s\"]+)(?:\s+\"([^\"]*)\")?\s*\]")
KEY_VALUE = lazy_compile(r"^\s*([A-Za-z][A-Za-z0-9-]*)\s*(?:=(.*)|[;#].*)?$")


# Commands that run another one, with their options that take a value (short letters, long names);
# timeout also takes a duration before the command.
WRAPPERS: dict[str, tuple[str, set[str]]] = {
    "sudo": (
        "ugChpUDRTrt",
        {
            "--user",
            "--group",
            "--chdir",
            "--host",
            "--prompt",
            "--other-user",
            "--role",
            "--type",
            "--close-from",
            "--command-timeout",
        },
    ),
    "doas": ("uC", set()),
    "env": ("uCS", {"--unset", "--chdir", "--split-string"}),
    "nice": ("n", {"--adjustment"}),
    "timeout": ("sk", {"--signal", "--kill-after"}),
    "time": ("fo", {"--format", "--output"}),
    "exec": ("a", set()),
    "command": ("", set()),
    "nohup": ("", set()),
}
ASSIGNMENT = lazy_compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def command_run(seg: list[str]) -> list[str]:
    """The command a simple command runs, from its program on: past VAR=value prefixes and
    wrappers such as sudo, env or timeout, with their options and values (`sudo -u deploy x`,
    `timeout 60 x`). `env -S 'x y'` runs the split string."""
    i = 0
    while i < len(seg):
        tok = seg[i]
        if ASSIGNMENT.match(tok):
            i += 1
            continue
        wrapper = WRAPPERS.get(tok.rsplit("/", 1)[-1])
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
                if name == "--split-string" and tok.rsplit("/", 1)[-1] == "env":
                    return split_words(value) + seg[i:]
                continue
            k = next((n for n, c in enumerate(opt[1:], 1) if c in letters), None)
            if k is not None:  # e.g. -u deploy, -udeploy, -Eu deploy
                value = opt[k + 1 :] or (seg[i] if i < len(seg) else "")
                if not opt[k + 1 :]:
                    i += 1
                if opt[k] == "S" and tok.rsplit("/", 1)[-1] == "env":
                    return split_words(value) + seg[i:]
        if tok.rsplit("/", 1)[-1] == "timeout" and i < len(seg):
            i += 1  # the duration
    return []


def split_words(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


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
    rules = got if isinstance(got := data.get("rules"), list) else []
    mode = data.get("mode") if data.get("mode") in MODES else DEFAULT_MODE
    return {
        "mode": mode,
        "log": data.get("log") is not False,
        "rules": [r for r in rules if isinstance(r, dict) and r.get("action") in ("deny", "ask", "allow")],
    }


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


def _config_value(raw: str) -> str:
    """A git config value as git reads it: quotes joined, \\-escapes undone, ; and # comments cut."""
    out, quoted, i = [], False, 0
    while i < len(raw):
        c = raw[i]
        if c == "\\" and i + 1 < len(raw):
            out.append({"n": "\n", "t": "\t", "b": "\b"}.get(raw[i + 1], raw[i + 1]))
            i += 2
            continue
        if c == '"':
            quoted = not quoted
        elif c in ";#" and not quoted:
            break
        else:
            out.append(c)
        i += 1
    return "".join(out).strip()


def config_files(gdir: Path) -> list[Path]:
    """The config files git reads for this repository, in order: system, global, the repository's
    own and its worktree's. Includes are followed by config_values."""
    files = []
    if not os.environ.get("GIT_CONFIG_NOSYSTEM"):
        files.append(Path(os.environ.get("GIT_CONFIG_SYSTEM") or "/etc/gitconfig"))
    if os.environ.get("GIT_CONFIG_GLOBAL"):
        files.append(Path(os.path.expanduser(os.environ["GIT_CONFIG_GLOBAL"])))
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME", "")
        files += [
            (Path(xdg) if os.path.isabs(xdg) else Path.home() / ".config") / "git" / "config",
            Path.home() / ".gitconfig",
        ]
    return files + [common_dir(gdir) / "config", gdir / "config.worktree"]


def config_values(gdir: Path) -> dict[tuple[str, str], dict[str, list[str]]]:
    """Every value git config may set for this repository, as {(section, subsection): {key: [values
    in the order read]}}, section and key lowercased. [include] and [includeIf] files are read
    whatever their condition, so a caller sees every value that could apply."""
    found: dict[tuple[str, str], dict[str, list[str]]] = {}

    def load(path: Path, depth: int) -> None:
        current, name = None, ""
        for line in read(path).splitlines():
            if sec := SECTION.match(line):
                name, sub = sec.group(1).lower(), sec.group(2)
                if sub is None and "." in name:  # the old [branch.feat] form
                    name, sub = name.split(".", 1)
                current = found.setdefault((name, sub or ""), {})
                continue
            if current is None or not (kv := KEY_VALUE.match(line)):
                continue
            key, value = kv.group(1).lower(), _config_value(kv.group(2)) if kv.group(2) is not None else "true"
            current.setdefault(key, []).append(value)
            if key == "path" and depth < 3 and name in ("include", "includeif"):
                target = Path(os.path.expanduser(value))
                load(target if target.is_absolute() else path.parent / target, depth + 1)

    for path in config_files(gdir):
        load(path, 0)
    for name, value in env_config():
        parts = name.split(".")
        if len(parts) >= 2:
            sec = (parts[0].lower(), ".".join(parts[1:-1]))
            found.setdefault(sec, {}).setdefault(parts[-1].lower(), []).append(value)
    return found


def env_config() -> list[tuple[str, str]]:
    """(key, value) pairs git takes from the environment: GIT_CONFIG_COUNT with GIT_CONFIG_KEY_n and
    GIT_CONFIG_VALUE_n, and GIT_CONFIG_PARAMETERS ('key'='value' ...), in the order git applies them."""
    pairs = []
    try:
        words = shlex.split(os.environ.get("GIT_CONFIG_PARAMETERS", ""))
    except ValueError:
        words = ["push.default=unreadable"]  # a push.default the guard can't settle
    pairs += [tuple(w.split("=", 1)) if "=" in w else (w, "true") for w in words]
    try:
        count = int(os.environ.get("GIT_CONFIG_COUNT", "0") or 0)
    except ValueError:
        count = 0
    for n in range(count):
        if f"GIT_CONFIG_KEY_{n}" in os.environ:
            pairs.append((os.environ[f"GIT_CONFIG_KEY_{n}"], os.environ.get(f"GIT_CONFIG_VALUE_{n}", "")))
    return pairs


def git_config(gdir: Path) -> dict[tuple[str, str], dict[str, str]]:
    """config_values with the last value of each key, the one git uses when only one file sets it."""
    return {sec: {k: v[-1] for k, v in keys.items()} for sec, keys in config_values(gdir).items()}


def normalize_remote(url: str) -> str:
    url = url.strip()
    m = re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://(?:[^/@]*@)?([^/:]+)(?::\d+)?/?(.*)$", url)
    if m:
        host, path = m.groups()
    elif m := re.match(r"^(?:[^@/]+@)?([^/:]+):(.*)$", url):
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
    entry = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "harness": os.environ.get("BRAINRC_GUARD_HARNESS") or "claude",
        "rule": rule,
        "decision": decision,
        "repo": repo_of(cwd) if cwd else None,
        "match": fragment(matched),
    }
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
