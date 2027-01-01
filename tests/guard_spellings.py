"""Generated spellings of every guard sample (#511): the ways review kept finding to write the same
command, so the guards are checked against all of them, not only against the samples as written.

variants(sample) gives each sample's spellings: wrapped (sudo, env X=1, timeout 5, nohup), its words
quoted, a path to its program, `bash -c '...'`, `echo '...' | sh`, a heredoc fed to sh, `$(...)` and
backticks, a line joined with a backslash, chained after `true &&`, and its program in a variable.
A sample that is more than one simple command gets only the spellings that wrap it whole.
mentions(sample) gives the places a sample is only text: a commit message, a search pattern, an echo.

tests/test_guard_spellings.py checks that each spelling gets the sample's decision and that no
mention gets one. Run this file to print the report: how many spellings get another decision, by rule.
"""

from __future__ import annotations

import os
import re
import shlex
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from guard_samples import BUILTIN, SECRETS  # noqa: E402

# A sample with one of these is more than one simple command, or holds one: it gets only the
# spellings that wrap it whole.
COMPOUND = re.compile(r"[;&|()`\n]|\$\(")
REDIRECT = re.compile(r"^\d*[<>]")


def _quote_all(word: str) -> str:
    """A word in single quotes even when it needs none (`'git'`), so the reader has to unquote it."""
    return "'" + word.replace("'", "'\\''") + "'"


def variants(sample: str) -> list[tuple[str, str]]:
    """(spelling, command) for each way to write sample that runs the same thing."""
    end = "\n" if "\n" in sample else ""  # a heredoc's last line ends before the substitution does
    whole = [
        ("bash -c", "bash -c " + shlex.quote(sample)),
        ("echo | sh", "echo " + shlex.quote(sample) + " | sh"),
        ("heredoc to sh", "sh <<'EOF'\n" + sample + "\nEOF"),
        ("$(...)", 'echo "$(' + sample + end + ')"'),
        ("backticks", "echo `" + sample.replace("\\", "\\\\").replace("`", "\\`").replace("$", "\\$") + end + "`"),
        ("true &&", "true && " + sample),
    ]
    try:
        words = shlex.split(sample.replace("\\", "\\\\"))  # a Windows path keeps its backslashes
    except ValueError:  # an unclosed quote: only the spellings that wrap it whole
        return whole
    if COMPOUND.search(sample):
        return whole
    prog, rest = words[0], " ".join(shlex.quote(w) if not REDIRECT.match(w) else w for w in words[1:])
    one = [
        ("sudo", "sudo " + sample),
        ("env X=1", "env X=1 " + sample),
        ("timeout 5", "timeout 5 " + sample),
        ("nohup", "nohup " + sample),
        ("quoted words", " ".join(w if REDIRECT.match(w) else _quote_all(w) for w in words)),
        ("variable", f"P={shlex.quote(prog)}; $P {rest}".rstrip()),
    ]
    if "/" not in prog:
        one.append(("path to program", "/usr/bin/" + sample))
    if len(words) > 1:
        one.append(("line join", f"{shlex.quote(prog)} \\\n{rest}"))
    return one + whole


def mentions(sample: str) -> list[tuple[str, str]]:
    """(place, command) for the places where sample is only text and nothing runs it."""
    text = '"' + sample + '"' if not set(sample) & set('"$`\\') else shlex.quote(sample)
    return [("commit message", "git commit -m " + text), ("search", "rg " + text), ("echo", "echo " + text)]


HOOKS = ROOT / "overrides" / "claude" / "hooks"


def _load(name: str, hooks: Path = HOOKS):
    import importlib.util

    sys.path.insert(0, str(hooks))
    spec = importlib.util.spec_from_file_location(f"{name}_spellings", hooks / f"{name}.py")
    assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Judge:
    """Both guards' decisions for a command, (outward, secrets), each (decision, rule) or None, run in a
    repository of its own with $BRAINRC_HOME set to a home of its own (SECRETS samples are format
    strings, so a brace is written {{ or }})."""

    def __init__(self, root: Path, hooks: Path = HOOKS):
        self.home, self.repo = root / "home", root / "repo"
        self.home.mkdir()
        (self.repo / ".git").mkdir(parents=True)
        (self.repo / ".git" / "HEAD").write_text("ref: refs/heads/feat\n", encoding="utf-8")
        os.environ["BRAINRC_HOME"] = str(self.home)
        self.outward, self.secrets = _load("guard_outward", hooks), _load("guard_secrets", hooks)
        self.conf = {"rules": [], "mode": "balanced"}

    def __call__(self, command: str) -> tuple[tuple[str, str] | None, tuple[str, str] | None]:
        out = self.outward.assess_bash(command, self.conf, self.repo)
        sec = self.secrets.decide("Bash", {"command": command}, str(self.repo))
        return (out[0], out[1]) if out else None, (sec[0], sec[2]) if sec else None

    def samples(self):
        """(rule, sample, is risky) for every sample and near miss, with {home} filled in."""
        for rule, (risky, near) in BUILTIN.items():
            yield from ((rule, s, True) for s in risky)
            yield from ((rule, s, False) for s in near)
        for rule, (_, risky, near) in SECRETS.items():
            yield from ((rule, s.format(home=self.home), True) for s in risky)
            yield from ((rule, s.format(home=self.home), False) for s in near)


def differences(judge: Judge):
    """(rule, sample, spelling, command, the sample's decision, the spelling's) for each spelling that
    gets another decision, and (rule, sample, place, command, None, decision) for each mention that asks."""
    for rule, sample, risky in judge.samples():
        expected = judge(sample)
        for kind, command in variants(sample):
            if (got := judge(command)) != expected:
                yield rule, sample, kind, command, expected, got
        if risky:
            for place, command in mentions(sample):
                if (got := judge(command)) != (None, None):
                    yield rule, sample, "mention: " + place, command, (None, None), got


def main() -> int:
    """Print the report; -v lists each spelling, --hooks DIR judges the guards in DIR (another
    checkout's overrides/claude/hooks, to compare)."""
    os.environ.setdefault("BRAINRC_GUARD_LOG", "0")
    hooks = Path(sys.argv[sys.argv.index("--hooks") + 1]) if "--hooks" in sys.argv else HOOKS
    with tempfile.TemporaryDirectory() as tmp:
        judge = Judge(Path(tmp).resolve(), hooks.resolve())
        total = sum(len(variants(s)) + (3 if r else 0) for _, s, r in judge.samples())
        found = list(differences(judge))
    by_rule = Counter(d[0] for d in found)
    print(f"{len(found)} of {total} spellings and mentions get another decision than their sample")
    for rule, n in sorted(by_rule.items(), key=lambda x: (-x[1], x[0])):
        kinds = Counter(d[2].split(":")[0] if d[2].startswith("mention") else d[2] for d in found if d[0] == rule)
        print(f"  {rule}: {n} ({', '.join(f'{k} {v}' for k, v in sorted(kinds.items()))})")
    if "-v" in sys.argv:
        for rule, _, kind, command, expected, got in found:
            print(f"{rule} [{kind}] {command!r}: expected {expected}, got {got}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
