"""What core's guard hooks share (E34, #407): the settings home, the wrappers a command runs through, the settings `brainrc apply` renders
into guard-rules.json, git config reads, and the decision log.

The hooks run without brainrc installed, so this module is stdlib only and never imports brainrc.
The log (#408) records each decision a guard makes: when, which harness, which rule, the decision,
the repository, and the words the rule matched, never the whole command, a file's contents or a
secret. `guard.log = false` in guard.local.toml turns it off; `brainrc guard stats` reads it.
"""

from __future__ import annotations

import json
import posixpath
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
    "stdbuf": ("ioe", {"--input", "--output", "--error"}),
    "ionice": ("cnpPu", {"--class", "--classdata", "--pid", "--pgid", "--uid"}),
    "setsid": ("", set()),
    "chrt": ("T", {"--sched-runtime", "--sched-period", "--sched-deadline"}),
    "taskset": ("", set()),
}
# Wrappers that take one more word before the command: timeout's duration, chrt's priority and
# taskset's CPU mask or list.
WRAPPER_POSITIONAL = {"timeout", "chrt", "taskset"}
ASSIGNMENT = lazy_compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")  # `P=git`, and `P+=it`, which adds to P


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
                    return command_run(split_words(value) + seg[i:])
                continue
            k = next((n for n, c in enumerate(opt[1:], 1) if c in letters), None)
            if k is not None:  # e.g. -u deploy, -udeploy, -Eu deploy
                value = opt[k + 1 :] or (seg[i] if i < len(seg) else "")
                if not opt[k + 1 :]:
                    i += 1
                if opt[k] == "S" and tok.rsplit("/", 1)[-1] == "env":
                    return command_run(split_words(value) + seg[i:])
        if tok.rsplit("/", 1)[-1] in WRAPPER_POSITIONAL and i < len(seg):
            i += 1  # timeout's duration, chrt's priority, taskset's CPU mask
    return []


def split_words(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


# The command reader (#511): one reading of a shell command for every guard. read_command() returns
# the simple commands that would run, with their words as the shell passes them, in the order they
# run: a substitution's commands before the command that holds them, and what a command hands to a
# shell (`bash -c '...'`, `eval ...`, `echo '...' | sh`, a heredoc or here-string fed to a shell)
# after it. A command it can't read is said so in Reading.unreadable, and the guards then ask.
SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
MAX_DEPTH = 4  # nested sh -c, eval and $(...) levels read; a deeper one is unreadable
SUBSTITUTED = "`...`"  # a word's part that a substitution fills in, which the guard can't know
PROSE = "…"  # stands for a prose word (Simple.masked): no rule's words match it
# Reserved words dropped where a command starts (`if git push; then ...`, `{ cd x; }`).
RESERVED = frozenset({"if", "then", "else", "elif", "fi", "while", "until", "do", "done", "!", "{", "}", "esac"})
DECLARE = frozenset({"export", "local", "declare", "typeset", "readonly"})
OPERATORS = ("&&", "||", ";;&", ";;", ";&", ";", "|&", "|", "&")
REDIRECTS = ("<<<", "<<-", "<<", "<>", "<&", ">>", ">|", ">&", "&>>", "&>", "<", ">")
NAME = lazy_compile(r"[A-Za-z_][A-Za-z0-9_]*")
ARRAY_START = lazy_compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
# `${C:-word}`, `${C=word}`, `${C:+word}`, and the same for `$1` or `$@`, which are unset here
# and an element or an indirect name (`${C[0]:-word}`, `${!C:-word}`), which the reader doesn't follow
DEFAULTED = lazy_compile(r"(!?)([A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]*\])?|[0-9]+|[@*])(:?[-=+])(.*)", re.S)
ARRAY_ITEM = lazy_compile(r"([A-Za-z_][A-Za-z0-9_]*)\[([^\]]*)\]")
# Files a shell runs by itself: its start-up files and git's hooks. Text written into one runs.
RUNS_ITSELF = lazy_compile(
    r"(?:^|/)(?:\.(?:bash|zsh|k|mk)shrc|\.(?:bash|zsh)rc|\.profile|\.bash_profile|\.bash_login|\.zprofile"
    r"|\.zshenv|\.zlogin|\.bash_logout)$|(?:^|/)\.git/hooks/[^/]+$|(?:^|/)\.husky/[^/]+$"
    r"|(?:^|/)\.config/fish/config\.fish$"
)
MAKEFILES = ("GNUmakefile", "makefile", "Makefile")
ANSI_C = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "v": "\v"}
ANSI_C.update({"\\": "\\", "'": "'", '"': '"', "?": "?"})
# Where a program's quoted words are only text (#479): echo's and printf's words, a search's
# pattern, a commit or tag message. Per searcher, the short options that take a value.
PATTERN_VALUE = {
    "grep": "efmABCdD",
    "egrep": "efmABCdD",
    "fgrep": "efmABCdD",
    "zgrep": "efmABCdD",
    "ugrep": "efmABCdDgKNt",
    "rg": "efgtTmABCjMEr",
    "ag": "GgmABCf",
    "ack": "gmABC",
}
MESSAGE_SUBCOMMANDS = frozenset({"commit", "tag", "notes", "merge", "revert"})
SAFE_TARGETS = frozenset({"/dev/null", "NUL", "nul", "-", "/dev/stdout", "/dev/stderr"})
# Programs a command's output can be piped into and stay text: they only show or search it.
TEXT_SINKS = frozenset({"grep", "egrep", "fgrep", "zgrep", "ugrep", "rg", "ag", "ack", "head", "tail", "wc", "cat"})
TEXT_SINKS |= {"less", "more", "cut", "tr", "nl"}


class _Word:
    """A word as read: text with quotes removed, where a $NAME stays as written and a substitution
    reads SUBSTITUTED; spans of the $NAMEs that may be filled in; the commands of its substitutions."""

    __slots__ = ("text", "raw", "quoted", "names", "subs", "unknown", "guessed")

    def __init__(self):
        self.text, self.raw, self.quoted, self.names, self.subs = "", "", False, [], []
        self.unknown = False  # holds an expansion the reader can't follow (`${X#a}`, `${#X}`)
        self.guessed = False  # holds `${C:-word}` or the like, read as its word


class Simple:
    """One simple command that runs. words are what the shell passes it; raws the same words as
    written (a Windows path keeps its backslashes there); quoted marks the words written with
    quotes or escapes. prose holds the indexes of quoted words with spaces that the program takes
    only as text (an echo's words, a search's pattern, a commit message), and opened those whose text
    runs as commands of its own (a `bash -c` string, eval's words, an echo piped into sh): the
    commands read from them come after this one. A command whose output is piped into a program that
    may run or save it (python3, tee, a file) leaks: it has no prose. redirects are (operator,
    target); stdin is the text a heredoc or here-string feeds it. depth counts the shells and substitutions around it, via how
    it was reached: "", "sh -c", "eval", "$()", "| sh", "<< sh"."""

    __slots__ = (
        "words",
        "raws",
        "quoted",
        "dynamic",
        "guessed",
        "prose",
        "opened",
        "fed",
        "into",
        "leaks",
        "redirects",
        "stdin",
        "depth",
        "via",
    )

    def __init__(self, words, raws, quoted, redirects, stdin, depth, via, dynamic=None):
        self.words, self.raws, self.quoted = words, raws, quoted
        self.dynamic: set[int] = dynamic or set()  # words holding a variable it didn't set or a substitution
        self.guessed: set[int] = set()  # words read through `${C:-word}` and the like: their text is read
        self.redirects, self.stdin, self.depth, self.via = redirects, stdin, depth, via
        self.prose, self.opened = prose_words(words, quoted), set()
        self.fed = False  # its stdin is read as commands (a shell fed a heredoc, a here-string or a pipe)
        self.into: Simple | None = None  # the command its output is piped into
        self.leaks = False  # its output is piped, at last, into a program that may run or save it

    def __repr__(self) -> str:
        return f"Simple({self.words!r}, depth={self.depth})"

    @property
    def run(self) -> list[str]:
        return command_run(self.words)

    def masked(self, opened: bool = False) -> list[str]:
        """words with each prose word (and, with opened, each opened one) swapped for PROSE."""
        hide = self.prose | self.opened if opened else self.prose
        return [PROSE if i in hide else w for i, w in enumerate(self.words)]

    def writes(self) -> bool:
        """A redirect writes a file (`> f`, `>> f`, `&> f`, `2> f`), not /dev/null or another stream."""
        return any(
            ">" in op and target not in SAFE_TARGETS and not op.endswith("&") for op, target in self.redirects
        ) or any(op.endswith(">&") and not re.fullmatch(r"\d*-?", target) for op, target in self.redirects)


class Reading:
    """What read_command makes of a command: the simple commands that run, flow (the same with "("
    and ")" around each subshell: parentheses, substitutions and what a shell is handed), and why it
    can't be read, if it can't. A command that can't be read keeps what was read, plus its words
    split on spaces as one more Simple, so a guard still sees every word."""

    __slots__ = ("commands", "flow", "unreadable", "text", "written")

    def __init__(self, text: str):
        self.written: dict[str, str | None] = {}  # a file the command writes -> the text, when known
        self.commands: list[Simple] = []
        self.flow: list = []
        self.unreadable: str | None = None
        self.text = text

    def fail(self, why: str) -> None:
        self.unreadable = self.unreadable or why


def prose_words(words: list[str], quoted: list[bool]) -> set[int]:
    """The indexes of words the program takes only as text: quoted, holding a space, and an echo's or
    printf's word, a search's pattern (-e's value or its first word), or a commit, tag, notes, merge or
    revert message (-m's value)."""
    run = command_run(words)
    start = len(words) - len(run)
    if not run or words[start:] != run:
        return set()  # `env -S 'x y'` runs words of its own
    name = _bare(run[0])
    found: list[int] = []
    if name in ("echo", "printf"):
        found = list(range(start + 1, len(words)))
    elif name in PATTERN_VALUE or (name == "git" and run[1:2] == ["grep"]):
        at = start + (2 if name == "git" else 1)
        found = _pattern_words(words, at, PATTERN_VALUE.get(name, "efmABCdDO"))
    elif name == "git" and len(run) > 1 and run[1] in MESSAGE_SUBCOMMANDS:
        for i in range(start + 2, len(words)):
            before = words[i - 1]
            if (
                before in ("-m", "--message")
                or re.fullmatch(r"-[a-zA-Z]*m", before)
                or words[i].startswith("--message=")
            ):
                found.append(i)
    return {i for i in found if quoted[i] and any(c.isspace() for c in words[i])}


def _pattern_words(words: list[str], at: int, takes: str) -> list[int]:
    """A searcher's pattern words: each -e/--regexp value, or its first word when none is given."""
    found, first, i, given = [], None, at, False
    while i < len(words):
        w = words[i]
        if w == "--":
            if first is None and i + 1 < len(words):
                first = i + 1
            break
        if w.startswith("--"):
            name = w.split("=", 1)[0]
            if name in ("--regexp", "--file"):
                given = True
                if "=" not in w and name == "--regexp":
                    found.append(i + 1)
                i += 1 if "=" in w else 2
                continue
        elif w.startswith("-") and len(w) > 1:
            for k, ch in enumerate(w[1:], 1):
                if ch in takes:
                    if ch in "ef":
                        given = True
                        if ch == "e" and k == len(w) - 1:
                            found.append(i + 1)
                    if k == len(w) - 1:
                        i += 1  # the value is the next word
                    break
        elif first is None:
            first = i
        i += 1
    return found if given else ([first] if first is not None else [])


def _bare(word: str) -> str:
    """A program's name with no folder, as on Windows too (C:\\tools\\rg.exe is rg)."""
    name = word.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for suffix in (".exe", ".cmd", ".bat", ".com"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


class _Lexer:
    """Cuts command text into tokens: ("word", _Word), ("op", str), ("redir", [op, target, body]),
    ("pattern", _Word) for a case pattern and ("arith", text) for `(( ... ))`. Heredoc bodies are
    cut out and hung on their redirect. error says why the text can't be read."""

    def __init__(self, text: str):
        self.s, self.i, self.error = text, 0, None

    def tokens(self, until_paren: bool = False) -> list:
        s, toks, pending, case, depth, start = self.s, [], [], [], 0, True
        while self.i < len(s) and not self.error:
            c = s[self.i]
            if c in " \t\r":
                self.i += 1
            elif c == "\\" and s.startswith("\n", self.i + 1):
                self.i += 2
            elif c == "\n":
                toks.append(("op", "\n"))
                self.i += 1
                self._bodies(pending)
                pending, start = [], True
            elif c == "#":
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end
            elif c == ")" and until_paren and depth == 0 and not (case and case[-1] == "pat"):
                self.i += 1
                return toks
            elif c == ")" and case and case[-1] == "pat":
                toks.append(("op", "pat)"))
                case[-1], start = "body", True
                self.i += 1
            elif c == "(" and case and case[-1] == "pat":
                self.i += 1  # `(a)`: a pattern's optional opening parenthesis
            elif c == "|" and case and case[-1] == "pat":
                self.i += 1  # `a|b)`: another pattern
            elif c == "(" and start and s.startswith("((", self.i):
                end = self._arith(self.i + 2)
                if end is None:
                    depth += 1
                    toks.append(("op", "("))
                    self.i += 1
                else:
                    toks.append(("arith", s[self.i + 2 : end - 2]))
                    self.i, start = end, False
            elif c in "()":
                depth += 1 if c == "(" else -1
                toks.append(("op", c))
                self.i += 1
                start = c == "("
            elif c in "<>" and not s.startswith("(", self.i + 1) or s.startswith(("&>",), self.i):
                self._redirect(toks, pending, "")
                start = False
            elif c in "&|;":
                op = next(o for o in OPERATORS if s.startswith(o, self.i))
                self.i += len(op)
                if op in (";;", ";&", ";;&") and case:
                    case[-1] = "pat"
                toks.append(("op", op))
                start = True
            else:
                word = self._word()
                if self.error:
                    break
                if re.fullmatch(r"\d+", word.raw) and s[self.i : self.i + 1] in ("<", ">"):
                    self._redirect(toks, pending, word.raw)  # 2>file, 3<&0
                    start = False
                    continue
                plain = word.text if not word.quoted else None
                if case and case[-1] == "pat":
                    if plain == "esac":
                        case.pop()
                        toks.append(("op", ";"))
                        start = True
                    else:
                        toks.append(("pattern", word))
                    continue
                if case and case[-1] == "body" and start and plain == "esac":
                    case.pop()
                    start = True
                    continue
                toks.append(("word", word))
                if case and case[-1] == "word":
                    case[-1] = "in"
                elif case and case[-1] == "in" and plain == "in":
                    case[-1] = "pat"
                    toks.append(("op", ";"))
                    start = True
                    continue
                elif start and plain == "case":
                    case.append("word")
                start = plain in RESERVED or plain in ("time", "coproc")
        if until_paren and not self.error:
            self.error = "a $( or ( that doesn't close"
        if pending and not self.error:
            for redir in pending:
                redir[2] = ""  # `cat <<EOF` with nothing after it: an empty body
        return toks

    def _redirect(self, toks: list, pending: list, fd: str) -> None:
        s = self.s
        op = next(o for o in REDIRECTS if s.startswith(o, self.i))
        self.i += len(op)
        while self.i < len(s) and s[self.i] in " \t":
            self.i += 1
        target = self._word() if self.i < len(s) and s[self.i] not in "\n;&|()<>" else _Word()
        redir = [fd + op, target, None]
        if op in ("<<", "<<-"):
            redir.append(target.quoted)
            pending.append(redir)
        toks.append(("redir", redir))

    def _bodies(self, pending: list) -> None:
        """Cut each pending heredoc's body out of the text, up to the line that ends it (or the end)."""
        s = self.s
        for redir in pending:
            delim, strip = redir[1].text, redir[0].endswith("<<-")
            start, at = self.i, self.i
            while at <= len(s):
                end = s.find("\n", at)
                line = s[at : len(s) if end < 0 else end]
                if (line.lstrip("\t") if strip else line) == delim:
                    redir[2] = s[start:at]
                    self.i = len(s) if end < 0 else end + 1
                    break
                if end < 0:
                    redir[2], self.i = s[start:], len(s)  # bash reads a heredoc with no end to the end
                    break
                at = end + 1

    def _arith(self, i: int) -> int | None:
        """The index past the `))` that closes arithmetic started before i, or None when the
        parentheses don't close that way (`$( (a) )` is a subshell, not arithmetic)."""
        s, depth = self.s, 2
        while i < len(s):
            if s[i] == "(":
                depth += 1
            elif s[i] == ")":
                depth -= 1
                if depth == 1:
                    return i + 2 if s.startswith(")", i + 1) else None
            i += 1
        return None

    def _word(self) -> _Word:
        s, w = self.s, _Word()
        begin = self.i
        while self.i < len(s) and not self.error:
            c = s[self.i]
            if c == "(" and not w.quoted and ARRAY_START.fullmatch(w.text):
                self._array(w)  # `A=(git push)`: an array's words
                continue
            if c in " \t\r\n;&|()":
                break
            if c in "<>":
                if s.startswith("(", self.i + 1):
                    self._substitution(w, self.i + 2, False)
                    continue
                break
            if c == "\\":
                if s.startswith("\n", self.i + 1):
                    self.i += 2
                    continue
                w.text += s[self.i + 1 : self.i + 2]
                w.quoted = True
                self.i += 2
            elif c == "'":
                end = s.find("'", self.i + 1)
                if end < 0:
                    self.error = "a ' that doesn't close"
                    break
                w.text += s[self.i + 1 : end]
                w.quoted, self.i = True, end + 1
            elif c == '"':
                self.i += 1
                self._double(w)
                w.quoted = True
            elif c == "$" and s.startswith("'", self.i + 1):
                self._ansi_c(w)
            elif c == "$" and s.startswith('"', self.i + 1):
                self.i += 2
                self._double(w)
                w.quoted = True
            elif c == "$":
                self._dollar(w, False)
            elif c == "`":
                self._backtick(w)
            else:
                w.text += c
                self.i += 1
        w.raw = s[begin : self.i]
        return w

    def _double(self, w: _Word, stop: str | None = '"') -> None:
        """The inside of "...", from self.i to past its closing quote (or, with stop None, the end:
        an unquoted heredoc's body)."""
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if stop and c == stop:
                self.i += 1
                return
            if c == "\\" and s[self.i + 1 : self.i + 2] in ("$", "`", '"', "\\", "\n"):
                nxt = s[self.i + 1]
                w.text += "" if nxt == "\n" else nxt
                self.i += 2
            elif c == "$":
                self._dollar(w, True)
            elif c == "`":
                self._backtick(w)
            else:
                w.text += c
                self.i += 1
            if self.error:
                return
        if stop:
            self.error = "a \" that doesn't close"

    def _ansi_c(self, w: _Word) -> None:
        """$'...': bash's C-style escapes (\\n, \\', \\x41, \\101, \\u00e9)."""
        s, i = self.s, self.i + 2
        w.quoted = True
        while i < len(s) and s[i] != "'":
            if s[i] == "\\" and i + 1 < len(s):
                nxt = s[i + 1]
                if nxt in ANSI_C:
                    w.text += ANSI_C[nxt]
                    i += 2
                    continue
                m = re.match(
                    r"x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})|([0-7]{1,3})|c(.)", s[i + 1 :]
                )
                if m:
                    hx, u4, u8, octal, ctrl = m.groups()
                    code = int(hx or u4 or u8, 16) if (hx or u4 or u8) else int(octal, 8) if octal else ord(ctrl) & 31
                    w.text += chr(min(code, 0x10FFFF))
                    i += 1 + len(m.group(0))
                    continue
                w.text += s[i : i + 2]
                i += 2
                continue
            w.text += s[i]
            i += 1
        if i >= len(s):
            self.error = "a $' that doesn't close"
        self.i = i + 1

    def _dollar(self, w: _Word, quoted: bool) -> None:
        s, i = self.s, self.i
        if s.startswith("$((", i) and (end := self._arith(i + 3)) is not None:
            body = s[i + 3 : end - 2]
            w.subs += _inner_substitutions(body)
            w.text += s[i:end]
            self.i = end
        elif s.startswith("$(", i):
            self._substitution(w, i + 2, quoted)
        elif s.startswith("${", i):
            depth, j = 1, i + 2
            while j < len(s) and depth:
                if s[j] == "\\":
                    j += 2
                    continue
                if s.startswith("$(", j):
                    sub = _Lexer(s)
                    sub.i = j + 2
                    sub.tokens(until_paren=True)
                    if sub.error:
                        self.error = sub.error
                        return
                    w.subs.append(s[j + 2 : sub.i - 1])
                    j = sub.i
                    continue
                depth += {"{": 1, "}": -1}.get(s[j], 0)
                j += 1
            if depth:
                self.error = "a ${ that doesn't close"
                return
            inner = s[i + 2 : j - 1]
            whole = ARRAY_ITEM.fullmatch(inner)
            given = DEFAULTED.fullmatch(inner)
            if NAME.fullmatch(inner) or whole:
                name = whole.group(1) if whole else inner
                split = bool(whole and whole.group(2) in ("@", "*"))  # "${A[@]}" is a word per element
                w.names.append((len(w.text), len(w.text) + len(inner) + 3, name, quoted and not split, None))
            elif given:
                # `${C:-git push}`: with C unset the default runs, and `${C:+git push}` runs its word
                # once C is set, so the word is read as the value, lexed as shell words
                sub = _Lexer(given.group(4))
                toks = sub.tokens()
                if sub.error:
                    self.error = sub.error
                    return
                words = [v for kind, v in toks if kind == "word"]
                w.subs += [inner for item in words for inner in item.subs]
                w.guessed = True
                name = given.group(2)
                if given.group(1) or "[" in name:
                    name = "!" + name  # an element or an indirect name: never one the command set
                value = [item.text for item in words]  # each its own word, a quoted one kept whole
                w.names.append((len(w.text), len(w.text) + len(inner) + 3, name, quoted, (given.group(3), value)))
            else:
                w.unknown = True  # `${X:-git}`, `${#X}`, `${X/a/b}`: the reader doesn't work these out
            w.text += s[i:j]
            self.i = j
        elif m := NAME.match(s, i + 1):
            w.names.append((len(w.text), len(w.text) + 1 + len(m.group(0)), m.group(0), quoted, None))
            w.text += s[i : m.end()]
            self.i = m.end()
        else:
            w.text += "$"
            self.i += 1

    def _array(self, w: _Word) -> None:
        """An array's words, `(a "b c" d)`, from the `(` at self.i past its `)`; they go in the word
        as one space-separated value, which is what `${A[@]}` gives back."""
        sub = _Lexer(self.s)
        sub.i = self.i + 1
        toks = sub.tokens(until_paren=True)
        if sub.error:
            self.error = sub.error
            return
        items = [v for kind, v in toks if kind == "word"]
        w.subs += [inner for item in items for inner in item.subs]
        w.unknown |= any(item.names or item.unknown for item in items)
        w.text += "(" + " ".join(item.text for item in items) + ")"
        self.i = sub.i

    def _substitution(self, w: _Word, at: int, quoted: bool) -> None:
        """$(...), <(...) or >(...) starting at the text just inside the parenthesis."""
        sub = _Lexer(self.s)
        sub.i = at
        sub.tokens(until_paren=True)
        if sub.error:
            self.error = sub.error
            return
        w.subs.append(self.s[at : sub.i - 1])
        w.text += SUBSTITUTED
        self.i = sub.i

    def _backtick(self, w: _Word) -> None:
        s, j, inner = self.s, self.i + 1, ""
        while j < len(s) and s[j] != "`":
            if s[j] == "\\" and s[j + 1 : j + 2] in ("$", "`", "\\"):
                inner += s[j + 1]
                j += 2
                continue
            inner += s[j]
            j += 1
        if j >= len(s):
            self.error = "a ` that doesn't close"
            return
        w.subs.append(inner)
        w.text += SUBSTITUTED
        self.i = j + 1


def _inner_substitutions(text: str) -> list[str]:
    """The commands of each $(...) and `...` in text that isn't itself a command: arithmetic, an
    unquoted heredoc's body."""
    lx, w = _Lexer(text), _Word()
    lx._double(w, stop=None)
    return w.subs if not lx.error else [text]


def _parse(toks: list) -> list:
    """Simple commands from tokens, as dicts of words, redirects and the words of case patterns
    and arithmetic (whose substitutions still run), with "(" and ")" kept, and each simple command
    fed by a pipe marked with the one before it."""
    items: list = []
    cur: dict = {"words": [], "redirs": [], "extra": [], "piped": None}
    header = func = False
    last_piped = None

    def close(op: str) -> None:
        nonlocal cur, header, last_piped
        if cur["words"] or cur["redirs"] or cur["extra"]:
            if header:
                loop = cur["words"][1] if header in ("for", "select") and len(cur["words"]) > 1 else None
                cur["extra"] += cur["words"]
                cur["words"] = []
                if loop is not None and NAME.fullmatch(loop.text):
                    var = _Word()  # `for d in ...`: d holds what the guard can't know
                    var.text = var.raw = loop.text + "=" + SUBSTITUTED
                    cur["words"] = [var]
            cur["piped"] = last_piped
            items.append(cur)
            last_piped = cur if op in ("|", "|&") else None
        elif op not in ("|", "|&"):
            last_piped = None
        cur = {"words": [], "redirs": [], "extra": [], "piped": None}
        if op not in ("|", "|&"):
            header = False

    for kind, val in toks:
        if kind == "word":
            plain = None if val.quoted else val.text
            if not cur["words"] and not cur["redirs"]:
                if plain in RESERVED or plain == "coproc":
                    continue
                if plain == "function":
                    func = True
                    continue
                if plain in ("for", "select", "case"):
                    header = plain
            if func and not cur["words"]:
                func = False
                cur["extra"].append(val)
                continue
            cur["words"].append(val)
        elif kind == "pattern":
            cur["extra"].append(val)
        elif kind == "redir":
            cur["redirs"].append(val)
        elif kind == "arith":
            w = _Word()
            w.subs = _inner_substitutions(val)
            cur["extra"].append(w)
        elif val == "(" and len(cur["words"]) == 1 and not cur["redirs"]:
            cur["extra"] += cur["words"]  # `f() { ...; }`: a function's name, not a command
            cur["words"], func = [], "parens"
        elif val == ")" and func == "parens":
            func = False
        elif val in ("(", ")"):
            close(";")
            items.append(val)
        else:
            close(val)
    close(";")
    return items


def read_command(command: str) -> Reading:
    """The simple commands command runs (see Reading and Simple)."""
    reading = Reading(command)
    _read(reading, command, 0, {}, "")
    for s in reversed(reading.commands):
        into = s.into
        if into is not None and not into.fed:
            run = into.run
            s.leaks = into.leaks or into.writes() or not run or _bare(run[0]) not in TEXT_SINKS
            if s.leaks:
                s.prose = set()  # `echo "os.system('git push')" | python3`: the text runs after all
    if reading.unreadable:
        words = command.split()
        if words:
            reading.commands.append(Simple(words, words, [False] * len(words), [], None, 0, "unread"))
    return reading


def _read(reading: Reading, text: str, depth: int, names: dict, via: str) -> None:
    if depth > MAX_DEPTH:
        reading.fail("commands nested deeper than the guard reads")
        return
    lexer = _Lexer(text)
    toks = lexer.tokens()
    if lexer.error:
        reading.fail(lexer.error)
    simples: dict[int, Simple] = {}
    for item in _parse(toks):
        if isinstance(item, str):
            reading.flow.append(item)
            continue
        for w in item["extra"] + item["words"] + [r[1] for r in item["redirs"]]:
            for inner in w.subs:
                _nested(reading, inner, depth, names, "$()")
        for r in item["redirs"]:
            if r[2] and len(r) > 3 and not r[3]:
                for inner in _inner_substitutions(r[2]):
                    _nested(reading, inner, depth, names, "$()")  # an unquoted heredoc's $(...) runs
        guessed: set[int] = set()
        words, raws, quoted, dynamic = _expand(item["words"], names, guessed)
        redirects = [(r[0], r[1].text) for r in item["redirs"]]
        stdin = next(
            (
                r[1].text + "\n" if r[0].endswith("<<<") else r[2]
                for r in reversed(item["redirs"])
                if r[0].endswith(("<<", "<<-", "<<<"))
            ),
            None,
        )
        simple = Simple(words, raws, quoted, redirects, stdin, depth, via, dynamic)
        simple.guessed = guessed

        simples[id(item)] = simple
        if not words and not redirects:
            continue
        reading.commands.append(simple)
        reading.flow.append(simple)
        _assign(words, names)
        for text in _written_and_run(simple, reading):
            _nested(reading, text, depth, names, "file")
        feeder = simples.get(id(item["piped"])) if item["piped"] else None
        if feeder is not None:
            feeder.into = simple
        for inner, how in _hands_on(simple, feeder, reading):
            _nested(reading, inner, depth, names, how)


def _path(word: str) -> str:
    """A written or run file's name, the same on every system (`~` stays as written)."""
    return posixpath.normpath(word.replace("\\", "/"))


def _written_and_run(simple: Simple, reading: Reading) -> list[str]:
    """Text a file runs, when the command wrote the file earlier: what echo, printf or cat of a
    heredoc writes into it (`> x.sh`, `>> x.sh`), read once a later command runs it (`sh x.sh`,
    `./x.sh`, `. x.sh`, `source x.sh`, `make` for a Makefile), or at once for a file that runs by
    itself (`~/.bashrc`, `.git/hooks/pre-commit`)."""
    found = []
    for op, target in simple.redirects:
        if ">" in op and not op.endswith("&") and target not in SAFE_TARGETS:
            text = _output(simple, reading.written) if simple.run else None
            key = _path(target)
            before = reading.written.get(key, "")
            reading.written[key] = (
                None if text is None or before is None else (before if op.endswith(">>") else "") + text + "\n"
            )
            if text is not None and RUNS_ITSELF.search(key):
                found.append(text)
    run = simple.run
    if not run:
        return found
    name, args = _bare(run[0]), [a for a in run[1:] if not a.startswith("-")]
    if name in SHELLS and not _reads_stdin(run):
        scripts = [a for a in [_script(run)] if a]
    elif re.fullmatch(r"python[\d.]*|node|perl|ruby|bun|deno", name) and (script := _script(run, "cmeE")):
        text = reading.written.get(_path(script))
        if text and simple.stdin is None:
            simple.stdin = text  # its code is judged as the text of a program that runs it
        scripts = []
    elif name in (".", "source") and args:
        scripts = [args[0]]
    elif name in ("make", "gmake"):
        given = [run[i + 1] for i in range(1, len(run) - 1) if run[i] in ("-f", "--file", "--makefile")]
        scripts = given or list(MAKEFILES)
    elif "/" in run[0].replace("\\", "/"):
        scripts = [run[0]]
    else:
        scripts = []
    for script in scripts:
        text = reading.written.get(_path(script))
        if text:
            found.append(
                "\n".join(line.lstrip("\t") for line in text.splitlines()) if name in ("make", "gmake") else text
            )
    return found


def _nested(reading: Reading, text: str, depth: int, names: dict, via: str) -> None:
    reading.flow.append("(")
    _read(reading, text, depth + 1, dict(names), via)
    reading.flow.append(")")


def _expand(
    words: list[_Word], names: dict, guessed: set[int] | None = None
) -> tuple[list[str], list[str], list[bool], set[int]]:
    """The words with the variables the command set filled in; an unquoted one holding spaces is
    split into more words, as the shell does. A variable it didn't set stays as written, and the
    words holding one, or a substitution, are dynamic: the guard can't know what they hold. The
    words read through `${C:-word}` and the like go in guessed."""
    out, raws, quoted, dynamic = [], [], [], set()
    for w in words:
        text, fields, pos, unknown = w.text, [""], 0, bool(w.subs) or w.unknown
        for start, end, name, in_quotes, default in w.names:
            value = names.get(name)
            parts_of = None
            if default is not None:
                op, word = default
                if op.endswith("+") or name not in names or (value == "" and op.startswith(":")):
                    value = " ".join(word)  # unset (or, with `:`, empty): the default; `+`: its word
                    parts_of = word  # unquoted, it gives these words, not the joined text split again
                    if op.endswith("=") and not name.startswith("!"):
                        names[name] = value
            fields[-1] += text[pos:start]
            if parts_of is not None and not in_quotes:
                if parts_of:
                    fields[-1] += parts_of[0]
                    fields += parts_of[1:]
                pos = end
                continue
            if value is None:
                unknown = True
                fields[-1] += text[start:end]
            elif in_quotes:
                fields[-1] += value
            else:
                parts = value.split()
                if not parts:
                    pass
                elif value[:1].isspace() and fields[-1]:
                    fields += parts
                else:
                    fields[-1] += parts[0]
                    fields += parts[1:]
                if parts and value[-1:].isspace():
                    fields.append("")
            pos = end
        fields[-1] += text[pos:]
        fields = [f for f in fields if f] or ([""] if w.quoted or not w.names else [])
        for f in fields:
            if unknown:
                dynamic.add(len(out))
            if w.guessed and guessed is not None:
                guessed.add(len(out))
            out.append(f)
            raws.append(w.raw)
            quoted.append(w.quoted)
    return out, raws, quoted, dynamic


def _assign(words: list[str], names: dict) -> None:
    """A command made only of VAR=value (after export, declare and the like) sets each variable; an
    array (`A=(git push)`) holds its words. `printf -v A '...'` sets A to what printf writes, and
    `read A` to what the guard can't know."""
    if words[:2] == ["printf", "-v"] and len(words) > 3 and NAME.fullmatch(words[2]):
        names[words[2]] = _printf(words[3:])
        return
    if words and words[0] in ("read", "mapfile", "readarray"):
        for w in words[1:]:
            if NAME.fullmatch(w):
                names[w] = None
        return
    sets = words[1:] if words and words[0] in DECLARE else words
    sets = [w for w in sets if not w.startswith("-")] if words and words[0] in DECLARE else sets
    if sets and all(ASSIGNMENT.match(w) for w in sets):
        for w in sets:
            name, value = w.split("=", 1)
            add, name = name.endswith("+"), name.rstrip("+")
            array = value.startswith("(") and value.endswith(")")
            if array:
                value = value[1:-1]
            known = None if "$" in value or SUBSTITUTED in value else value
            if add and name in names:  # `P+=it` adds to P, `A+=(push)` adds an element
                old = names[name]
                known = None if old is None or known is None else (f"{old} {known}" if array else old + known)
            names[name] = known


def _printf(args: list[str]) -> str:
    """What printf writes for these words: its format with each %s filled in, escapes read."""
    rest = list(args[1:])
    fmt = re.sub(r"%[-+ #0-9.]*[sbdq]", lambda _: rest.pop(0) if rest else "", args[0])
    return _unescape(fmt) + (" " + " ".join(rest) if rest else "")


def _hands_on(simple: Simple, feeder: Simple | None, reading: Reading) -> list[tuple[str, str]]:
    """Command text simple hands to a shell: a shell's -c string, eval's words, or, for a shell that
    reads its standard input, the heredoc or here-string fed to it or the words echo, printf or cat
    of a heredoc pipe into it. Text a variable, a substitution or another program fills in isn't
    known, so it runs unseen, as a script file does (`sh x.sh`, `curl ... | sh`)."""
    words, found = simple.words, []
    for i, w in enumerate(words):
        name = _bare(w)
        if name in SHELLS:
            for j in range(i + 1, len(words) - 1):
                flag = words[j]
                if not flag.startswith("-") or flag == "--":
                    break
                if "c" in flag.lstrip("-") and not flag.startswith("--"):
                    found.append((j + 1, words[j + 1], "sh -c"))
                    break
        elif name == "eval" and i + 1 < len(words):
            found.append((i + 1, " ".join(words[i + 1 :]), "eval"))
            simple.opened |= set(range(i + 1, len(words)))
    out = []
    for i, text, how in found:
        simple.opened.add(i)
        unseen = (simple.dynamic - simple.guessed) & ({i} | (set(range(i, len(words))) if how == "eval" else set()))
        if not unseen:
            out.append((text, how))  # text a variable or a substitution fills in runs unseen, as a script file does
    run = simple.run
    if run and _bare(run[0]) in SHELLS and _reads_stdin(run):
        if simple.stdin is not None:
            simple.fed = True
            out.append((simple.stdin, "<< sh"))
        elif feeder is not None:
            fed = _output(feeder, reading.written)
            if fed is not None:  # what curl or cat of a file writes runs unseen, as a script file does
                simple.fed = True
                out.append((fed, "| sh"))
        else:  # `sh < x.sh`: runs the file, read when the command wrote it
            for op, target in simple.redirects:
                if op.endswith("<") and not op.endswith("<<") and reading.written.get(_path(target)):
                    simple.fed = True
                    out.append((reading.written[_path(target)], "< sh"))
    return out


def _script(run: list[str], inline: str = "c") -> str | None:
    """The script file a shell or an interpreter runs: its first word that isn't an option or an
    option's value (`bash -o errexit x.sh`); None when it runs inline code (-c) or a module (-m)."""
    i = 1
    while i < len(run):
        w = run[i]
        if w == "--":
            return run[i + 1] if i + 1 < len(run) else None
        if w in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file", "-r", "-I", "-W", "-X"):
            i += 2
            continue
        if w.startswith(("-", "+")) and len(w) > 1:
            if not w.startswith("--") and (set(w[1:]) & set(inline + "m")):
                return None
            i += 1
            continue
        return w
    return None


def _reads_stdin(run: list[str]) -> bool:
    """A shell with no -c and no script to run reads its commands from standard input."""
    for w in run[1:]:
        if w == "-s":
            return True
        if not w.startswith("-") or w == "--":
            return False
        if "c" in w.lstrip("-") and not w.startswith("--"):
            return False
    return True


def _output(feeder: Simple, written: dict | None = None) -> str | None:
    """What echo, printf or cat of a heredoc writes, or of a file the command wrote earlier; None for
    any other program."""
    run = feeder.run
    if not run:
        return None
    name, args = _bare(run[0]), run[1:]
    start = len(feeder.words) - len(run)
    if name == "echo":
        while args and re.fullmatch(r"-[neE]+", args[0]):
            args = args[1:]
        feeder.opened |= set(range(len(feeder.words) - len(args), len(feeder.words)))
        return " ".join(args).replace("\\n", "\n") if "-e" in run[1:3] else " ".join(args)
    if name == "printf" and args:
        feeder.opened |= set(range(start + 1, len(feeder.words)))
        return _printf(args)
    if name == "cat" and not args and feeder.stdin is not None:
        return feeder.stdin
    if name == "cat" and written and len(args) == 1:
        return written.get(_path(args[0]))
    return None


def _unescape(text: str) -> str:
    return re.sub(r"\\(.)", lambda m: ANSI_C.get(m.group(1), m.group(0)), text)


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
