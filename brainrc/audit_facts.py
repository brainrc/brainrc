"""`brainrc audit-facts` (#154): check a pack's checkable claims and sort them into TRUE, FALSE and
UNVERIFIED.

A pack declares claim extractors in pack.toml, each a pattern and a read-only check command:

    [[claims]]
    name = "repository"
    pattern = '`(acme/[a-z0-9-]+)`'           # group 1, or the whole match, is the claim
    check = ["gh", "api", "repos/{claim}", "--silent"]
    false_output = 'HTTP 404'                  # FALSE only when the output says so too

The audit reads the pack's dated facts references (or its `paths`), runs each check once per
claim with `{claim}` filled in, never through a shell, from an empty temporary folder: exit 0 is TRUE, an
exit in `false_exit` is FALSE, anything else (another exit, a timeout, a program that isn't there)
is UNVERIFIED. It runs only on demand: validate checks the declarations and never runs one.

A check runs only if READ_ONLY lists its program and that program's rule accepts every word: a
lookup (`gh api` GET, `git ls-remote`, `curl` and `wget --spider` on an http(s) URL, `host`,
`dig`, `nslookup`, `getent hosts`), never a shell, an interpreter or a script. On top of that, a
command core's guard would ask about, or one any pack's [[guard.deny]] or [[guard.ask]] matches
(whatever its scope), is refused. A refused check's claim stays UNVERIFIED. So a check never
pushes, posts or writes, here or on a remote.
"""

from __future__ import annotations

import fnmatch
import functools
import importlib.util
import json
import re
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import config, facts, guard, plugins
from .config import ConfigError, expand, tilde
from .sources import Source, load_pack, parse_frontmatter, sources

CLAIM = "{claim}"
DEFAULT_FALSE_EXIT = (1,)
DEFAULT_TIMEOUT = 30
STATUSES = ("TRUE", "FALSE", "UNVERIFIED")
URL = re.compile(r"^https?://[^\s]+$")


def _words(args: list[str], flags: set[str], valued: set[str], short: str = "") -> tuple[list[str], str | None]:
    """args' positionals, or why one option isn't allowed: `flags` take no value, `valued` take
    the next word or `=value`, and `short` letters may be bundled (-fsS)."""
    positionals, i = [], 0
    while i < len(args):
        a = args[i]
        name = a.split("=", 1)[0]
        if not a.startswith("-") or a == "-":
            positionals.append(a)
        elif a in flags:
            pass
        elif name in valued:
            if "=" not in a:
                i += 1
                if i >= len(args):
                    return [], f"{a} needs a value"
        elif short and len(a) > 1 and a[1] != "-" and all(ch in short for ch in a[1:]):
            pass
        else:
            return [], f"{a} isn't an option the audit allows"
        i += 1
    return positionals, None


def _gh(args: list[str]) -> str | None:
    if args[:1] != ["api"]:
        return "only `gh api` runs"
    pos, why = _words(
        args[1:],
        {"--silent", "-i", "--include", "--paginate"},
        {"--jq", "-q", "--template", "-t", "--hostname", "--method", "-X"},
    )
    for flag in ("--method", "-X"):
        for i, a in enumerate(args):
            value = (
                a.split("=", 1)[1]
                if a.startswith(flag + "=")
                else (args[i + 1] if a == flag and i + 1 < len(args) else None)
            )
            if value is not None and value.upper() != "GET":
                return f"`gh api {flag} {value}` isn't a read"
    if why:
        return why
    if len(pos) != 1 or pos[0].strip("/").lower() == "graphql":
        return "`gh api` takes one REST endpoint, read with GET"
    return None


def _git(args: list[str]) -> str | None:
    if args[:1] != ["ls-remote"]:
        return "only `git ls-remote` runs"
    pos, why = _words(
        args[1:],
        {"--heads", "--tags", "--branches", "--refs", "--exit-code", "--quiet", "--symref", "-h", "-t", "-b", "-q"},
        set(),
    )
    if why:
        return why
    if any("::" in p for p in pos[:1]):
        return "a remote helper (`<transport>::`) can run a command"
    return None if pos else "`git ls-remote` needs a repository"


def _curl(args: list[str]) -> str | None:
    pos, why = _words(
        args,
        {
            "--fail",
            "--fail-with-body",
            "--silent",
            "--show-error",
            "--head",
            "--location",
            "--ipv4",
            "--ipv6",
            "--compressed",
        },
        {"--max-time", "-m", "--connect-timeout", "--retry", "--max-redirs"},
        "fsSIL46",
    )
    if why:
        return why
    return None if pos and all(URL.match(p) for p in pos) else "`curl` reads http(s) URLs only"


def _wget(args: list[str]) -> str | None:
    if "--spider" not in args:
        return "`wget` runs only with --spider, which saves nothing"
    pos, why = _words(
        args, {"--spider", "--quiet", "--server-response", "--no-verbose", "-nv"}, {"--timeout", "--tries"}, "qS46"
    )
    if why:
        return why
    return None if pos and all(URL.match(p) for p in pos) else "`wget` reads http(s) URLs only"


def _host(args: list[str]) -> str | None:
    pos, why = _words(args, set(), {"-t", "-W"}, "46a")
    return why or (None if 1 <= len(pos) <= 2 else "`host` takes a name and, optionally, a server")


def _dig(args: list[str]) -> str | None:
    pos, why = _words(args, set(), {"-t", "-p", "-c", "-q"}, "46")
    return why or (None if pos else "`dig` needs a name")


def _nslookup(args: list[str]) -> str | None:
    opts = [a for a in args if a.startswith("-")]
    if any(not re.fullmatch(r"-[a-z]+(=[\w.-]+)?", a) for a in opts):
        return "`nslookup` takes -option or -option=value only"
    return None if 1 <= len(args) - len(opts) <= 2 else "`nslookup` takes a name and, optionally, a server"


def _getent(args: list[str]) -> str | None:
    if (
        args[:1] not in (["hosts"], ["ahosts"], ["ahostsv4"], ["ahostsv6"])
        or len(args) < 2
        or any(a.startswith("-") for a in args[1:])
    ):
        return "only `getent hosts NAME` (or ahosts) runs"
    return None


# The programs a check may run, each with a rule for its words (a reason to refuse, or None).
# Shells, interpreters and scripts aren't here: what they do can't be read from their words.
READ_ONLY = {
    "gh": _gh,
    "git": _git,
    "curl": _curl,
    "wget": _wget,
    "host": _host,
    "dig": _dig,
    "nslookup": _nslookup,
    "getent": _getent,
}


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
    entry: int = 0  # the extractor's place in pack.toml's [[claims]]: names may repeat by mistake


def _extractors(src: Source) -> list[dict]:
    entries = src.meta.get("claims", [])
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def claim_errors(src: Source) -> list[str]:
    """What validate reports about a pack's [[claims]] beyond the schema's types: a pattern that
    doesn't compile, a check without {claim}, or one the audit would refuse. Nothing runs."""
    errors, seen = [], {}
    for i, e in enumerate(_extractors(src), 1):
        where = f"{src.name}:pack.toml: [[claims]] #{i} ({e.get('name', '?')})"
        name = str(e.get("name", ""))
        if name in seen:
            errors.append(f"{where}: `name` repeats [[claims]] #{seen[name]}'s; give each its own")
        seen.setdefault(name, i)
        for key in ("pattern", "false_output"):
            try:
                re.compile(str(e.get(key, "")))
            except re.error as err:
                errors.append(f"{where}: `{key}` isn't a regular expression ({err})")
        check = e.get("check")
        if isinstance(check, list) and check and all(isinstance(w, str) for w in check):
            if not any(CLAIM in w for w in check):
                errors.append(f"{where}: `check` never uses {CLAIM}")
            elif reason := _refused_for_every_claim(check, guard.rules([src])):
                errors.append(f"{where}: the audit would refuse `check`: {reason}")
    return errors


# Claims validate tries a check with: a plain word, and a URL, for a check whose claim is the whole
# URL (curl {claim}). The run still checks each real claim's command before it runs.
STAND_INS = ("x", "https://x.example/x")


def _refused_for_every_claim(check: list[str], pack_rules: list[dict]) -> str | None:
    """Why the audit would refuse `check` whatever the claim, or None if some claim gets it run."""
    reasons = [refusal(_argv(check, claim), pack_rules) for claim in STAND_INS]
    return None if None in reasons else reasons[0]


def _files(src: Source, entry: dict) -> list[Path]:
    """The files an extractor reads: its `paths` globs under the pack, else the dated facts."""
    globs = entry.get("paths")
    if not isinstance(globs, list) or not globs:
        return [f.path for f in facts.facts(src)]
    found = []
    for p in sorted(src.root.rglob("*")):
        rel = p.relative_to(src.root).as_posix()
        if (
            p.is_file()
            and not any(part.startswith(".") for part in p.relative_to(src.root).parts)
            and any(fnmatch.fnmatch(rel, str(g)) for g in globs)
        ):
            found.append(p)
    return found


def extract(src: Source) -> list[Claim]:
    """Each claim each extractor finds, in extractor, file and line order (frontmatter skipped)."""
    dated = {f.path: f for f in facts.facts(src)}
    found = []
    for index, e in enumerate(_extractors(src)):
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
                    found.append(
                        Claim(
                            src.name,
                            str(e.get("name", "claim")),
                            m.group(1) if m.groups() else m.group(0),
                            src.rel(path).split(":", 1)[-1],
                            n,
                            fact.verified.isoformat() if fact and fact.verified else "",
                            fact.owner if fact else "",
                            entry=index,
                        )
                    )
    return found


def _argv(check: list[str], claim: str) -> list[str]:
    return [str(w).replace(CLAIM, claim) for w in check]


@functools.lru_cache(maxsize=1)
def _hook():
    """Core's guard hook as a module: the same evaluator every harness's guard runs."""
    path = config.REPO / "overrides" / "claude" / "hooks" / "guard_outward.py"
    spec = importlib.util.spec_from_file_location("brainrc_guard_outward", path)
    assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def refusal(argv: list[str], pack_rules: list[dict]) -> str | None:
    """Why the audit won't run argv, or None: its program isn't in READ_ONLY or its rule refuses a
    word, the guard asks about it, or a pack rule matches it (its scope ignored). A pack rule sees
    the words only, which is enough because no READ_ONLY program runs another command."""
    if not argv:
        return "an empty command"
    if "/" in argv[0] or "\\" in argv[0]:
        return f"{argv[0]}: name a program on PATH, not a path"
    prog = argv[0].lower().removesuffix(".exe")
    rule = READ_ONLY.get(prog)
    if rule is None:
        return f"{argv[0]} isn't a read-only program the audit runs ({', '.join(sorted(READ_ONLY))})"
    if reason := rule(argv[1:]):
        return f"{prog}: {reason}"
    command = shlex.join(argv)
    hook = _hook()
    found = hook.pack_rule("Bash", command, [{**r, "scope": None} for r in pack_rules], config.REPO)
    for action in ("deny", "ask"):
        if action in found:
            pack, reason = found[action][:2]
            return f"{reason} ({pack} pack guard rule)"
    reason = hook.reason_for(command)
    return f"{reason} (brainrc guard)" if reason else None


def _program(prog: str, root: Path) -> str | None:
    """The program on PATH that argv[0] names, or None: never one inside the pack, which a bare
    name could reach on Windows (the current folder) or through a relative PATH entry, and never
    a batch file."""
    found = shutil.which(prog)
    if not found:
        return None
    path = Path(found).resolve()
    if path == root or root in path.parents or path.suffix.lower() in (".bat", ".cmd"):
        return None  # a batch file runs through cmd.exe, which reads a claim's & | as commands
    return str(path)


def run(claims: list[Claim], srcs: dict[str, Source], pack_rules: list[dict]) -> None:
    """Fill in each claim's command, status and detail; each command runs once, from an empty
    folder, so no file in the pack (a .git/config, a program named like one on PATH) takes part."""
    done: dict[tuple, tuple[str, str]] = {}
    with tempfile.TemporaryDirectory(prefix="brainrc-audit-") as empty:
        for c in claims:
            src = srcs[c.pack]
            entry = _extractors(src)[c.entry]
            check = got if isinstance(got := entry.get("check"), list) else []
            c.command = _argv(check, c.claim)
            key = (c.pack, tuple(c.command))
            if key not in done:
                done[key] = _check(src, entry, c.command, pack_rules, Path(empty))
            c.status, c.detail = done[key]


def _check(src: Source, entry: dict, argv: list[str], pack_rules: list[dict], cwd: Path) -> tuple[str, str]:
    if not plugins.trusted(src):
        return "UNVERIFIED", (
            f"not run: set `run_validator = true` for [{src.key}] in packs.local.toml if you trust this pack's commands"
        )
    if reason := refusal(argv, pack_rules):
        return "UNVERIFIED", f"refused: {reason}"
    program = _program(argv[0], src.root.resolve())
    if program is None:
        return "UNVERIFIED", f"can't run: {argv[0]} not found"
    false_exit = entry.get("false_exit", list(DEFAULT_FALSE_EXIT))
    timeout = entry.get("timeout", DEFAULT_TIMEOUT)
    try:
        proc = subprocess.run(
            [program, *argv[1:]],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout if isinstance(timeout, (int, float)) else DEFAULT_TIMEOUT,
        )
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
            check = _extractors(by_name[c.pack])[c.entry].get("check")
            c.command = _argv(check if isinstance(check, list) else [], c.claim)
            c.status, c.detail = "UNVERIFIED", "not run (--list)"
    else:
        run(claims, by_name, guard.rules([s for s in sources() if not s.is_core] + srcs))
    if as_json:
        totals = {s: sum(c.status == s for c in claims) for s in STATUSES}
        print(
            json.dumps(
                {
                    "packs": [{"pack": s.name, "root": tilde(s.root)} for s in srcs],
                    "ran": not listed,
                    "totals": totals,
                    "claims": [{k: v for k, v in asdict(c).items() if k != "entry"} for c in claims],
                },
                indent=2,
            )
        )
    else:
        print(report(claims, srcs, listed))
    return 1 if any(c.status == "FALSE" for c in claims) else 0
