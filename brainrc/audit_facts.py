"""`brainrc audit-facts` (#154): check a pack's checkable claims and sort them into TRUE, FALSE and
UNVERIFIED.

A pack declares claim extractors in pack.toml, each a pattern and a read-only check command:

    [[claims]]
    name = "repository"
    pattern = '`(acme/[a-z0-9-]+)`'           # group 1, or the whole match, is the claim
    check = ["gh", "api", "repos/{claim}", "--silent"]
    false_output = 'HTTP 404'                  # FALSE only when the output says so too

The audit reads the pack's dated facts references (or its `paths`), runs each check once per
claim with `{claim}` filled in, never through a shell, from the pack's root: exit 0 is TRUE, an
exit in `false_exit` is FALSE, anything else (another exit, a timeout, a program that isn't there)
is UNVERIFIED. It runs only on demand: validate checks the declarations and never runs one.

Before a check runs, the guard decides: a command core's guard would ask about, one any pack's
[[guard.deny]] or [[guard.ask]] matches (whatever its scope), or one in WRITERS is refused and its
claim stays UNVERIFIED. So a check never pushes, posts or writes, here or on a remote.
"""
from __future__ import annotations

import fnmatch
import functools
import importlib.util
import json
import re
import shlex
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import config, facts, guard, plugins
from .config import ConfigError, expand, tilde
from .sources import Source, load_pack, parse_frontmatter, sources

CLAIM = "{claim}"
PYTHON = "{python}"  # check[0] only: the Python running brainrc, so a pack's script runs anywhere
DEFAULT_FALSE_EXIT = (1,)
DEFAULT_TIMEOUT = 30
STATUSES = ("TRUE", "FALSE", "UNVERIFIED")
# Programs that write files here, refused on top of what the guard asks about.
WRITERS = frozenset({"rm", "rmdir", "mv", "cp", "tee", "touch", "mkdir", "dd", "chmod", "chown",
                     "chgrp", "ln", "truncate", "install", "shred", "unlink", "rsync", "scp"})
# Options that make curl or wget send data, change the method, or write a file.
SENDS = re.compile(r"^(-d|--data.*|-F|--form.*|-T|--upload-file|-o|--output|-O|--remote-name.*|"
                   r"--post-data|--post-file|--body-data|--body-file|--method|-X|--request)(=.*)?$")


@dataclass
class Claim:
    pack: str
    extractor: str
    claim: str
    file: str
    line: int
    verified: str = ""
    owner: str = ""
    status: str = "UNVERIFIED"
    command: list[str] = field(default_factory=list)
    detail: str = ""


def _extractors(src: Source) -> list[dict]:
    entries = src.meta.get("claims", [])
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def claim_errors(src: Source) -> list[str]:
    """What validate reports about a pack's [[claims]] beyond the schema's types: a pattern that
    doesn't compile, a check without {claim}, or one the audit would refuse. Nothing runs."""
    errors = []
    for i, e in enumerate(_extractors(src), 1):
        where = f"{src.name}:pack.toml: [[claims]] #{i} ({e.get('name', '?')})"
        for key in ("pattern", "false_output"):
            try:
                re.compile(str(e.get(key, "")))
            except re.error as err:
                errors.append(f"{where}: `{key}` isn't a regular expression ({err})")
        check = e.get("check")
        if isinstance(check, list) and check and all(isinstance(w, str) for w in check):
            if not any(CLAIM in w for w in check):
                errors.append(f"{where}: `check` never uses {CLAIM}")
            elif reason := refusal(_argv(check, "x"), guard.rules([src])):
                errors.append(f"{where}: the audit would refuse `check`: {reason}")
    return errors


def _files(src: Source, entry: dict) -> list[Path]:
    """The files an extractor reads: its `paths` globs under the pack, else the dated facts."""
    globs = entry.get("paths")
    if not isinstance(globs, list) or not globs:
        return [f.path for f in facts.facts(src)]
    found = []
    for p in sorted(src.root.rglob("*")):
        rel = p.relative_to(src.root).as_posix()
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(src.root).parts) \
                and any(fnmatch.fnmatch(rel, str(g)) for g in globs):
            found.append(p)
    return found


def extract(src: Source) -> list[Claim]:
    """Each claim each extractor finds, in extractor, file and line order (frontmatter skipped)."""
    dated = {f.path: f for f in facts.facts(src)}
    found = []
    for e in _extractors(src):
        try:
            pattern = re.compile(str(e.get("pattern", "")))
        except re.error:
            continue  # validate reports it
        for path in _files(src, e):
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            start = parse_frontmatter(lines)[1]
            fact = dated.get(path)
            for n, line in enumerate(lines[start:], start + 1):
                for m in pattern.finditer(line):
                    found.append(Claim(src.name, str(e.get("name", "claim")), m.group(1) if m.groups() else m.group(0),
                                       src.rel(path).split(":", 1)[-1], n,
                                       fact.verified.isoformat() if fact and fact.verified else "",
                                       fact.owner if fact else ""))
    return found


def _argv(check: list[str], claim: str) -> list[str]:
    argv = [w.replace(CLAIM, claim) for w in check]
    if argv and argv[0] == PYTHON:
        argv[0] = sys.executable
    return argv


@functools.lru_cache(maxsize=1)
def _hook():
    """Core's guard hook as a module: the same evaluator every harness's guard runs."""
    path = config.REPO / "overrides" / "claude" / "hooks" / "guard_outward.py"
    spec = importlib.util.spec_from_file_location("brainrc_guard_outward", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def refusal(argv: list[str], pack_rules: list[dict]) -> str | None:
    """Why the audit won't run argv, or None: the guard asks about it, a pack rule matches it (its
    scope ignored), or it writes."""
    if not argv:
        return "an empty command"
    prog = Path(argv[0]).name.lower().removesuffix(".exe")
    if prog in WRITERS or (prog == "sed" and any(a.startswith(("-i", "--in-place")) for a in argv[1:])):
        return f"{prog} writes files"
    if prog in ("curl", "wget") and any(SENDS.match(a) for a in argv[1:]):
        return f"{prog} with that option sends data or writes a file"
    command = shlex.join(argv)
    hook = _hook()
    found = hook.pack_rule("Bash", command, [{**r, "scope": None} for r in pack_rules], config.REPO)
    for action in ("deny", "ask"):
        if action in found:
            pack, reason = found[action]
            return f"{reason} ({pack} pack guard rule)"
    reason = hook.reason_for(command)
    return f"{reason} (brainrc guard)" if reason else None


def run(claims: list[Claim], srcs: dict[str, Source], pack_rules: list[dict]) -> None:
    """Fill in each claim's command, status and detail; each command runs once."""
    done: dict[tuple, tuple[str, str]] = {}
    for c in claims:
        src = srcs[c.pack]
        entry = next(e for e in _extractors(src) if str(e.get("name", "claim")) == c.extractor)
        check = entry.get("check") if isinstance(entry.get("check"), list) else []
        c.command = _argv([str(w) for w in check], c.claim)
        key = (c.pack, tuple(c.command))
        if key not in done:
            done[key] = _check(src, entry, c.command, pack_rules)
        c.status, c.detail = done[key]


def _check(src: Source, entry: dict, argv: list[str], pack_rules: list[dict]) -> tuple[str, str]:
    if not plugins.trusted(src):
        return "UNVERIFIED", (f"not run: set `run_validator = true` for [{src.key}] in packs.local.toml "
                              "if you trust this pack's commands")
    if reason := refusal(argv, pack_rules):
        return "UNVERIFIED", f"refused: {reason}"
    false_exit = entry.get("false_exit", list(DEFAULT_FALSE_EXIT))
    timeout = entry.get("timeout", DEFAULT_TIMEOUT)
    try:
        proc = subprocess.run(argv, cwd=src.root, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=timeout if isinstance(timeout, (int, float)) else DEFAULT_TIMEOUT)
    except FileNotFoundError:
        return "UNVERIFIED", f"can't run: {argv[0]} not found"
    except subprocess.TimeoutExpired:
        return "UNVERIFIED", f"no answer within {timeout}s"
    except OSError as e:
        return "UNVERIFIED", f"can't run: {e.strerror or e}"
    if proc.returncode == 0:
        return "TRUE", "exit 0"
    if isinstance(false_exit, list) and proc.returncode in false_exit:
        want = entry.get("false_output")
        if not want or re.search(str(want), (proc.stdout or "") + (proc.stderr or "")):
            return "FALSE", f"exit {proc.returncode}"
        return "UNVERIFIED", f"exit {proc.returncode}, but the output doesn't match false_output"
    return "UNVERIFIED", f"exit {proc.returncode}"


def _sources(pack: str | None) -> list[Source]:
    if pack:
        return [load_pack(expand(pack).resolve())]
    return [s for s in sources() if not s.is_core]


def _shown(argv: list[str]) -> str:
    """argv as a shell would quote it, with brainrc's Python written as {python}."""
    if argv and argv[0] == sys.executable:
        return " ".join([PYTHON, *([shlex.join(argv[1:])] if argv[1:] else [])])
    return shlex.join(argv)


def report(claims: list[Claim], srcs: list[Source], listed: bool) -> str:
    lines = []
    for src in srcs:
        mine = [c for c in claims if c.pack == src.name]
        if not _extractors(src):
            lines.append(f"{src.name}: no [[claims]] in pack.toml")
            continue
        counts = ", ".join(f"{sum(c.status == s for c in mine)} {s}" for s in STATUSES)
        lines.append(f"{src.name}: {len(mine)} claims" + ("" if listed else f", {counts}"))
        for c in mine:
            dated = f" (verified {c.verified}{', owner ' + c.owner if c.owner else ''})" if c.verified else ""
            head = "LISTED" if listed else c.status
            lines.append(f"  {head:<10} {c.extractor} `{c.claim}` at {c.file}:{c.line}{dated}")
            lines.append(f"  {'':<10} {_shown(c.command)}" + ("" if listed else f": {c.detail}"))
    return "\n".join(lines)


def cmd_audit_facts(pack: str | None = None, as_json: bool = False, listed: bool = False) -> int:
    """Exit 1 when a claim is FALSE or a pack can't be read; UNVERIFIED alone exits 0."""
    try:
        srcs = _sources(pack)
    except ConfigError as e:
        print(f"ERROR {e}")
        return 1
    if not srcs:
        print("No pack is enabled: name one with --pack <path>.")
        return 0
    claims = [c for s in srcs for c in extract(s)]
    by_name = {s.name: s for s in srcs}
    if listed:
        for c in claims:
            entry = next(e for e in _extractors(by_name[c.pack]) if str(e.get("name", "claim")) == c.extractor)
            c.command = _argv([str(w) for w in entry.get("check", [])], c.claim)
            c.status, c.detail = "UNVERIFIED", "not run (--list)"
    else:
        run(claims, by_name, guard.rules([s for s in sources() if not s.is_core] + srcs))
    if as_json:
        totals = {s: sum(c.status == s for c in claims) for s in STATUSES}
        print(json.dumps({"packs": [{"pack": s.name, "root": tilde(s.root)} for s in srcs],
                          "ran": not listed, "totals": totals,
                          "claims": [asdict(c) for c in claims]}, indent=2))
    else:
        print(report(claims, srcs, listed))
    return 1 if any(c.status == "FALSE" for c in claims) else 0
