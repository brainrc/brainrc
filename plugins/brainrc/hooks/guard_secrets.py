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
  (a search with no path walks the call's folder, and `cd`/`pushd` move it) → deny, so the agent can't sign its own approval.
- Writing guard-rules.json or guard.local.toml, with an edit tool or a Bash command that names one
  and isn't a plain read (#414) → deny, so the agent can't loosen its own guard.
- Writing a file git runs (`.git/hooks/*`, core.hooksPath, `.git/config`) or setting a `git config`
  key that names a program (#473) → ask, since the next git command would run it.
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
UNSURE_REASON = ("a search runs after a cd the guard can't follow, so it may walk the settings home "
                 "and its gate key; check the folder")


CWD_VARS = re.compile(r"\$(?:\{(PWD|OLDPWD)\}|(PWD|OLDPWD)(?![A-Za-z0-9_]))")


def _call_vars(path: str, cwd: str | None, oldpwd: str | None = None) -> str:
    """$PWD and $OLDPWD read from the call, not the hook's own environment (#471). An $OLDPWD the
    command never set stays as it is, so it names no real folder."""
    def sub(m: re.Match) -> str:
        name = m.group(1) or m.group(2)
        value = cwd if name == "PWD" else oldpwd
        return value if value else m.group(0).replace("$", "\x00")
    return CWD_VARS.sub(sub, path) if cwd or oldpwd else path


def _full(path: str, cwd: str | None) -> Path:
    """path with ~ and $VARS expanded, a relative one read from the call's cwd (#455): the hook's
    own folder is wherever the harness started it."""
    full = Path(os.path.expandvars(os.path.expanduser(_call_vars(path, cwd))))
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


# Searchers that walk the call's folder when given no path (`rg x`, `grep -r x`, `find -name k`), and
# per program the short options that take a value, so `-e PAT` and `-g GLOB` aren't read as paths.
SEARCHERS = {"grep": "efmABCdD", "egrep": "efmABCdD", "fgrep": "efmABCdD", "zgrep": "efmABCdD",
             "rg": "efgtTmABCjMEr", "ag": "GgmABCf", "ack": "gmABC", "fd": "eEtdjcSxX", "fdfind": "eEtdjcSxX"}
SEP = (";", "&&", "||", "|", "&", "(", ")", "|&", ";;", "\n")


def _walk_paths(words: list[str]) -> list[str] | None:
    """The folders a searcher walks: its path arguments, or ["."] when it names none, so a search
    run in the settings home or above it counts (#470). None for anything that isn't one."""
    prog = PurePath(words[0].replace("\\", "/")).name
    args = words[1:]
    if prog == "find":
        while args and args[0] in ("-H", "-L", "-P") or (args and args[0].startswith(("-O", "-D"))):
            args = args[2:] if args[0] == "-D" else args[1:]
        paths = []
        for a in args:
            if a.startswith("-") or a in ("(", "!", ","):
                break
            paths.append(a)
        return paths or ["."]
    if prog not in SEARCHERS or (prog in ("grep", "egrep", "fgrep", "zgrep") and not _walks(words)):
        return None
    takes, positional, pattern_given, i = SEARCHERS[prog], [], False, 0
    while i < len(args):
        a = args[i]
        if a == "--":
            positional += args[i + 1:]
            break
        if a.startswith("--"):
            pattern_given |= a.split("=", 1)[0] in ("--regexp", "--file")
            if a in ("--regexp", "--file", "--glob", "--type", "--max-count", "--exec", "--exec-batch"):
                i += 1
            if a in ("--exec", "--exec-batch"):
                break
        elif a.startswith("-") and len(a) > 1:
            for j, ch in enumerate(a[1:]):
                if ch in takes:
                    pattern_given |= ch in "ef" and prog != "fd"
                    if prog in ("fd", "fdfind") and ch in "xX":
                        i = len(args)
                    elif j == len(a) - 2:
                        i += 1
                    break
        else:
            positional.append(a)
        i += 1
    paths = positional if pattern_given else positional[1:]
    return paths or ["."]


def _closing_paren(command: str, i: int) -> int | None:
    """The index just past the `)` that closes the `(` before i, skipping quoted text and
    escapes, or None when it never closes."""
    depth, quote = 1, ""
    while i < len(command):
        ch = command[i]
        if ch == "\\" and quote != "'":
            i += 2
            continue
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if not depth:
                return i + 1
        i += 1
    return None


def _lift_substitutions(command: str) -> tuple[str, list[str]] | None:
    """command with each `$(...)` and `` `...` `` outside single quotes swapped for a word the
    guard can't read (`D=$(echo .config)` stays one assignment), and the commands inside, which run
    first in a subshell. `$((...))` is arithmetic and runs nothing. A `#` that starts a word starts
    a comment, dropped up to the end of its line; one inside a word (`a#b`) is text. None when a
    substitution doesn't close."""
    out, inner, i, quote = [], [], 0, ""
    while i < len(command):
        ch = command[i]
        if ch == "\\" and quote != "'":
            out.append(command[i:i + 2])
            i += 2
            continue
        if ch == "#" and not quote and (i == 0 or command[i - 1] in " \t\n;&|("):
            end = command.find("\n", i)  # a comment: dropped up to the end of its line, then on
            i = len(command) if end < 0 else end
            continue
        if ch in "'\"" and quote in ("", ch):
            quote = "" if quote else ch
        elif command.startswith("$(", i) and quote != "'":
            j = _closing_paren(command, i + 2)
            if j is None:
                return None
            body = command[i + 2:j - 1]
            if not (body.startswith("(") and body.endswith(")")):
                inner.append(body)
            out.append(SUBSTITUTED)
            i = j
            continue
        elif ch == "`" and quote != "'":
            j = i + 1
            while j < len(command) and command[j] != "`":
                j += 2 if command[j] == "\\" else 1
            if j >= len(command):
                return None
            inner.append(command[i + 1:j])
            out.append(SUBSTITUTED)
            i = j + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out), inner


def _segments(command: str) -> list[list[str]] | None:
    """The command's simple commands, in order, with "(" and ")" kept as their own items. A
    command substitution's commands come first, inside their own "(" and ")"."""
    # A substitution that doesn't close is judged as written, unlifted, rather than not at all.
    command, inner = _lift_substitutions(command) or (command, [])
    first: list[list[str]] = []
    for body in inner:
        segments = _segments(body)
        if segments is None:
            return None
        first += [["("], *segments, [")"]]
    try:
        lex = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=True)
        lex.commenters = ""  # comments are gone already; a # inside a word (`a#b`) is text
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return None
    out, cur = [], []
    for tok in tokens:
        if tok in SEP:
            if cur:
                out.append(cur)
            if tok in ("(", ")"):
                out.append([tok])
            cur = []
        else:
            cur.append(tok)
    return first + out + [cur] if cur else first + out


SUBSTITUTED = "`...`"  # stands for a $(...) whose output the guard can't know
VAR = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
# xargs's short options that take a value, and long ones that take one as the next word.
XARGS_VALUE, XARGS_LONG = "aEdILnPs", {"--arg-file", "--delimiter", "--max-args", "--max-procs",
                                       "--max-chars", "--process-slot-var"}
# Searchers that skip hidden folders unless told not to, and the options that tell them.
HIDDEN_SKIPPERS = {"rg": ".u", "ag": "u", "fd": "Hu", "fdfind": "Hu"}
HIDDEN_LONG = ("--hidden", "--unrestricted")
UNSURE = "a search from a folder the guard can't tell"


def _run_words(words: list[str]) -> list[str]:
    """The words from the program a simple command runs on: past VAR=value, wrappers such as nice,
    timeout, env or command (guard_common's list), builtin, and xargs with its options."""
    while True:
        words = guard_common.command_run(words)
        if words and words[0] == "builtin":
            words = words[1:]
            continue
        if not words or PurePath(words[0].replace("\\", "/")).name != "xargs":
            return words
        i = 1
        while i < len(words) and words[i].startswith("-") and words[i] != "-":
            opt = words[i]
            i += 1
            if opt == "--":
                break
            if opt.startswith("--"):
                i += opt in XARGS_LONG
                continue
            k = next((n for n, c in enumerate(opt[1:], 1) if c in XARGS_VALUE), None)
            if k is not None and k == len(opt) - 1:
                i += 1
        words = words[i:]


def _expand(word: str, cur: str | None, prev: str | None, assigned: dict[str, str]) -> str | None:
    """word with $PWD, $OLDPWD, variables the command set and ones the environment holds filled
    in. None when it can't be told, as with $(...) or a variable that's set nowhere."""
    if "`" in word or "$(" in word:
        return None
    word = _call_vars(word, cur, prev) if cur else word
    if "\x00" in word:
        return None
    unknown = False

    def sub(m: re.Match) -> str:
        nonlocal unknown
        name = m.group(1) or m.group(2)
        value = assigned.get(name, os.environ.get(name))
        unknown |= value is None or "\x00" in value
        return value or ""
    word = VAR.sub(sub, word)
    return None if unknown or "$" in word else word


def _cd_target(words: list[str], cur: str | None, prev: str | None,
               assigned: dict[str, str] | None = None) -> tuple[bool, str | None]:
    """(is a cd, the folder it moves to or None when it can't be told) for `cd`/`pushd` words.
    prev is "" when no cd has run yet, so `cd -` stays put."""
    args = [w for w in words[1:] if not (w.startswith("-") and w != "-")]
    if not args:
        return True, str(Path.home()) if words[0] == "cd" else cur
    if args[0] == "-":
        return True, cur if prev == "" else prev
    bare = VAR.fullmatch(args[0])
    if bare and (bare.group(1) or bare.group(2)) not in {**os.environ, **(assigned or {}), "PWD": "", "OLDPWD": ""}:
        return True, str(Path.home())  # `cd $NOPE`: a variable set nowhere leaves a bare cd, which goes to ~
    target = _expand(args[0], cur, prev, assigned or {})
    if target is None:
        return True, None
    target = os.path.expanduser(target)
    if not os.path.isabs(target):
        if cur is None:
            return True, None
        target = os.path.join(cur, target)
    return True, os.path.normpath(target)


def _sees_hidden(prog: str, words: list[str], assigned: dict[str, str] | None = None,
                 prefix: list[str] = ()) -> bool:
    """A searcher that skips hidden folders by default was told to walk them (`rg --hidden`,
    `rg -uu`, `fd -H`), or reads a config file that could tell it to: RIPGREP_CONFIG_PATH from the
    environment, set earlier in the command, or set before the program (`env NAME=value rg`)."""
    if prog == "rg" and (os.environ.get("RIPGREP_CONFIG_PATH") or (assigned or {}).get("RIPGREP_CONFIG_PATH")
                         or any(w.startswith("RIPGREP_CONFIG_PATH=") and w != "RIPGREP_CONFIG_PATH="
                                for w in prefix)):
        return True
    letters, takes = HIDDEN_SKIPPERS[prog], SEARCHERS[prog]
    for w in words[1:]:
        if w == "--":
            break
        if w.split("=", 1)[0] in HIDDEN_LONG:
            return True
        if w.startswith("-") and not w.startswith("--"):
            for ch in w[1:]:
                if ch in letters:
                    return True
                if ch in takes:
                    break
    return False


def _hidden_between(path: str, cwd: str | None) -> bool:
    """The way down from path to the settings home passes a hidden folder (`~` to `~/.config`)."""
    try:
        down = guard_common.settings_home().resolve().relative_to(_full(path, cwd).resolve())
    except (OSError, RuntimeError, ValueError):
        return False
    return any(part.startswith(".") for part in down.parts)


def _stacked(command: str, cwd: str | None) -> tuple[str, bool] | None:
    """Follow `cd` and `pushd` from segment to segment (#471), and judge each segment from the
    folder it runs in, a search with no path included (#470). (what it reaches, sure): not sure
    when a search with no path or a relative one runs after a cd the guard can't follow."""
    segments = _segments(command)
    if segments is None:
        return None
    start = os.path.abspath(cwd) if cwd else os.getcwd()
    cur, prev, dirs, saved, assigned = start, "", [], [], {}
    for words in segments:
        if words == ["("]:
            saved.append((cur, prev, list(dirs), dict(assigned)))
            continue
        if words == [")"]:
            if saved:
                cur, prev, dirs, assigned = saved.pop()
            continue
        sets = words[1:] if words[0] in ("export", "local", "declare", "typeset", "readonly") else words
        if sets and all(guard_common.ASSIGNMENT.match(w) for w in sets):  # D=../..; cd $D
            for w in sets:
                name, value = w.split("=", 1)
                expanded = _expand(value, cur, prev, assigned)
                assigned[name] = expanded if expanded is not None else "\x00"  # set, but to what can't be told
            continue
        raw, words = words, _run_words(words)
        if not words:
            continue
        prefix = raw[:len(raw) - len(words)]  # VAR=value and wrapper words before the program
        prog = PurePath(words[0]).name
        if prog in ("cd", "pushd", "chdir"):
            _, target = _cd_target([prog if prog != "chdir" else "cd"] + words[1:], cur, prev, assigned)
            if prog == "pushd":
                dirs.append(cur)
            if target != cur:
                cur, prev = target, cur
            continue
        if prog == "popd":
            if dirs:  # an empty stack is an error that leaves the folder as it was
                cur, prev = dirs.pop(), cur
            continue
        if cur is not None:
            words = [_call_vars(w, cur, prev or None) for w in words]
            if cur != start and (found := _gate_words(" ".join(shlex.quote(w) for w in words), cur)):
                return found, True
        prog = PurePath(words[0].replace("\\", "/")).name
        for path in _walk_paths(words) or []:
            full = os.path.expanduser(path)
            if cur is None:
                if not os.path.isabs(full):
                    return UNSURE, False
            if _is_home(full, cur):
                return "settings home", True
            if _above_home(full, cur) and (prog not in HIDDEN_SKIPPERS or _sees_hidden(prog, words, assigned, prefix)
                                           or not _hidden_between(full, cur)):
                return "a folder above the settings home", True
    return None


def _stacked_gate_file(command: str, cwd: str | None) -> str | None:
    found = _stacked(command, cwd)
    return found[0] if found and found[1] else None


def bash_gate_unsure(command: str, cwd: str | None = None) -> str | None:
    """A search whose folder the guard lost track of (`cd "$(x)"; grep -r k`): asked, not denied."""
    found = _stacked(command, cwd)
    return found[0] if found and not found[1] else None


def bash_gate_file(command: str, cwd: str | None = None) -> str | None:
    """The command as a whole from the call's folder, then each segment from the folder its `cd`s
    leave it in."""
    return _gate_words(command, cwd) or _stacked_gate_file(command, cwd)


def _gate_words(command: str, cwd: str | None = None) -> str | None:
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
    # No path searches the call's folder, so it counts as `.` (#470).
    if (name := next((n for t in (path or ".", glob) if (n := gate_file(t, home_too=True, cwd=cwd))), None)):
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
        lex.commenters = ""  # shlex's default would cut the rest of the command at any #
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


GIT_RUNS_REASON = ("git runs this file (a hook, or config that names a program), so writing it can run "
                   "commands later; check what it does")
# `git config` keys that name a program or folder git runs from (#473).
GIT_RUNS_KEYS = re.compile(r"^(core\.(hookspath|fsmonitor|sshcommand|pager|editor|askpass)"
                           r"|alias\..+|diff\..+\.(textconv|command)|filter\..+\.(clean|smudge|process)"
                           r"|credential\.helper|sequence\.editor)$", re.I)


def _hook_dirs(cwd: str | None) -> list[Path]:
    """The folders git runs hooks from for the call's repository: its .git/hooks (a worktree's too)
    and core.hooksPath, read relative to the top of the work tree."""
    start = Path(cwd) if cwd else Path.cwd()
    gdir = guard_common.git_dir(start)
    if gdir is None:
        return []
    gdir = gdir if gdir.is_absolute() else start / gdir
    dirs = [gdir / "hooks", guard_common.common_dir(gdir) / "hooks"]
    top = next((d for d in (start, *start.parents) if (d / ".git").exists()), start)
    for value in guard_common.config_values(gdir).get(("core", ""), {}).get("hookspath", []):
        hp = Path(os.path.expanduser(value))
        dirs.append(hp if hp.is_absolute() else top / hp)
    return dirs


def git_runs_file(path: str, cwd: str | None = None) -> str | None:
    """`.git/hooks/<name>`, a file in core.hooksPath, or a repository's .git/config, which git
    reads programs from (#473). The words for the log: the path's last two parts."""
    clean = path.strip("\"'").replace("\\", "/")
    if not clean:
        return None
    parts = PurePath(clean).parts
    for i in range(len(parts) - 1):
        if parts[i] == ".git" and (parts[i + 1] == "hooks" or (parts[i + 1] in ("config", "config.worktree")
                                                               and i + 2 == len(parts))):
            return "/".join(parts[i:i + 3])
    try:
        full = Path(os.path.normpath(os.path.abspath(_full(clean, cwd))))
        for d in _hook_dirs(cwd):
            d = Path(os.path.normpath(os.path.abspath(d)))
            if full == d or d in full.parents:
                return "core.hooksPath/" + full.name
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def bash_git_runs_write(command: str, cwd: str | None = None) -> str | None:
    """A command that may write a file git runs: it names one and redirects output or runs anything
    but a plain reader (`cp x .git/hooks/pre-commit`, `tee`, `git log --output=.git/hooks/x`), or
    sets a `git config` key that names a program (`git config core.hooksPath ../h`)."""
    try:
        words = shlex.split(command.split("<<", 1)[0])
    except ValueError:
        words = command.split()
    for i, w in enumerate(words):
        if _name(w) == "git" and "config" in words[i + 1:i + 6]:
            rest = words[words.index("config", i + 1) + 1:]
            keys = [r for r in rest if not r.startswith("-")]
            if keys and GIT_RUNS_KEYS.match(keys[0]) and len(keys) > 1 \
                    and not any(r in ("--get", "--get-all", "--list", "-l", "--unset", "--unset-all") for r in rest):
                return "git config " + keys[0].lower()
    named = next((n for w in words for c in re.split(r"[=<>]", w) if c and (n := git_runs_file(c, cwd))), None)
    if named is None:
        return None
    return named if _writes(command) else None


def _name(word: str) -> str:
    return PurePath(word.replace("\\", "/")).name


def _writes(command: str) -> bool:
    """The command redirects output, or some program in it isn't a plain reader."""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        tokens = command.split()
    if any(set(tok) & set(">") for tok in tokens):
        return True
    starts = [0] + [i + 1 for i, tok in enumerate(tokens) if tok in SEP]
    progs = [_name(tokens[i]) for i in starts if i < len(tokens) and tokens[i] not in SEP]
    return not (progs and all(prog in READERS for prog in progs))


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
    if tool == "Bash" and (name := bash_gate_unsure(str(tool_input.get("command", "")), cwd)):
        return "ask", UNSURE_REASON, "gate-file-unsure", name
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit") and (name := git_runs_file(path, cwd)):
        return "ask", GIT_RUNS_REASON, "git-runs-write", name
    if tool == "Bash" and (name := bash_git_runs_write(str(tool_input.get("command", "")), cwd)):
        return "ask", GIT_RUNS_REASON, "git-runs-write", name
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
