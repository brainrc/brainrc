#!/usr/bin/env python3
"""Check a pull request's diff for what AGENTS.md asks of every PR (#424, #428).

Usage: python3 scripts/check_pr.py --base REF [--head REF] [--no-changelog] [--risk-high]

- Release files: VERSION and CHANGELOG.md are the release workflow's to write, and dist/ is build
  output, so a PR that changes them fails. (validate already checks the plugin manifests and
  package.json against `brainrc plugin`, so a hand edit there fails there.)
- Changelog: a PR adds exactly one changelog.d/<branch>.md fragment. `--no-changelog` (the
  `no-changelog` label, for a docs-only fix) allows none, never two.
- Silenced checks: every added line that skips a test (`unittest.skip*`, `skipTest`, `SkipTest`)
  or silences a linter (`# noqa`, `# type: ignore`, `# pyright: ignore`, `# pragma: no cover`, and
  in a YAML file zizmor's `# zizmor: ignore[...]`) says why on that line.
  Only added lines count, so the ones already on main are grandfathered without a baseline file.
  `# noqa: E402` alone needs none: it marks an import after `sys.path.insert`, the repo's idiom.
- Workflows: risk.yml runs on pull_request, so a PR runs its own copy and could set its own label,
  and any workflow with pull-requests: write could relabel it afterwards. A PR that edits a file
  under .github/workflows/ or .github/actions/, or scripts/risk_pr.py, fails unless it carries
  `risk:high` (`--risk-high`), the grade brainrc risk gives such a PR. This is a tripwire for a
  workflow that stops labelling by mistake, not a guard against a deliberate change: this script,
  validate.yml and risk.yml all run as the PR has them, so a PR can drop the check or add the label
  itself. Nothing may trust the risk label until labelling moves to a run that only main's copy
  controls (for example workflow_run).

Diffs are taken from the merge base of --base and --head, as GitHub shows a PR. Prints one ERROR
line per problem, with its file and line; exits 1 on any.
"""

from __future__ import annotations

import argparse
import ast
import io
import re
import subprocess
import sys
import tokenize

RELEASE_FILES = ("VERSION", "CHANGELOG.md")
# Paths (a trailing / is a folder) that need risk:high. validate.yml's pr-files step waits for the
# risk label when a PR touches one; keep its pattern in step (tests/test_check_pr.py checks it).
RISK_PATHS = (".github/workflows/", ".github/actions/", "scripts/risk_pr.py")
BUILD_DIRS = ("dist/",)
FRAGMENT = re.compile(r"^changelog\.d/(?!README\.md$)[^/]+\.md$")
FSTRING_TOKENS = {
    getattr(tokenize, n) for n in ("FSTRING_START", "FSTRING_MIDDLE", "FSTRING_END") if hasattr(tokenize, n)
}  # Python 3.12+ splits f-strings into these
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

# A reason is a word of three or more letters left on the line once the marker and its codes go.
WORD = re.compile(r"[A-Za-z]{3,}")
COMMENT_MARKERS = (
    ("# noqa", re.compile(r"#\s*noqa\b(?::\s*[A-Z]+\d+(?:\s*,\s*[A-Z]+\d+)*)?", re.I)),
    ("# type: ignore", re.compile(r"#\s*type:\s*ignore\b(?:\[[^\]]*\])?")),
    ("# pragma: no cover", re.compile(r"#\s*pragma:\s*no\s*cover\b")),
    ("# pyright: ignore", re.compile(r"#\s*pyright:\s*ignore\b(?:\[[^\]]*\])?")),
)
# zizmor reads its ignore comments in workflow and action YAML.
YAML_MARKERS = (("# zizmor: ignore", re.compile(r"#\s*zizmor:\s*ignore\b(?:\[[^\]]*\])?")),)
YAML_SUFFIXES = (".yml", ".yaml")
# A skip says why in a non-empty string on the same line: skip("why"), skipTest("why"),
# SkipTest("why"), and skipIf/skipUnless(cond, "why") with the string after the condition.
SKIP = re.compile(r"(?:\bunittest\.|@)(skip)\b(?!If|Unless)|\.(skipTest)\b|\braise\s+(?:unittest\.)?(SkipTest)\b")
SKIP_COND = re.compile(r"(?:\bunittest\.|@)(skipIf|skipUnless)\b")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def changed(base: str, head: str) -> list[tuple[str, str]]:
    """(status letter, path) for each file the PR touches; a rename shows as D old and A new."""
    out = git("diff", "--name-status", "--no-renames", f"{base}...{head}")
    return [(line[0], line.split("\t")[-1]) for line in out.splitlines() if line]


def added_lines(base: str, head: str) -> list[tuple[str, int, str]]:
    """(path, line number in head, text) for each line the PR adds."""
    out = git("diff", "--no-color", "--no-ext-diff", "--no-renames", "--unified=0", f"{base}...{head}")
    found, path, line = [], None, 0
    for raw in out.splitlines():
        if raw.startswith("+++ "):
            path = raw[6:] if raw.startswith("+++ b/") else None
        elif m := HUNK.match(raw):
            line = int(m.group(1))
        elif raw.startswith("+") and path:
            found.append((path, line, raw[1:]))
            line += 1
    return found


def release_problems(files: list[tuple[str, str]], no_changelog: bool) -> list[str]:
    problems = [
        f"{path}: the release workflow writes this file; leave it to the release (AGENTS.md)"
        for _, path in files
        if path in RELEASE_FILES
    ]
    problems += [f"{path}: dist/ is build output; don't commit it" for _, path in files if path.startswith(BUILD_DIRS)]
    fragments = [path for status, path in files if status == "A" and FRAGMENT.match(path)]
    if len(fragments) > 1:
        problems.append(f"changelog.d: add one fragment per PR, not {len(fragments)} ({', '.join(fragments)})")
    elif not fragments and not no_changelog:
        problems.append(
            "changelog.d: add one fragment, changelog.d/<branch>.md (see its README), or label "
            "a docs-only PR `no-changelog`"
        )
    return problems


def needs_risk_high(path: str) -> bool:
    return any(path.startswith(p) if p.endswith("/") else path == p for p in RISK_PATHS)


def risk_problems(files: list[tuple[str, str]], risk_high: bool) -> list[str]:
    if risk_high:
        return []
    return [
        f"{path}: a PR that edits a workflow, an action or the risk decision runs its own copy, so "
        "it needs the risk:high label (the risk run adds it; a fork's run can't, so a maintainer "
        "does); re-run this check once it's there"
        for _, path in files
        if needs_risk_high(path)
    ]


def _has_reason(rest: str) -> bool:
    return bool(WORD.search(rest))


def split_lines(source: str) -> dict[int, tuple[str, str]]:
    """line number -> (its comment, its code with every string blanked), from Python's tokenizer,
    so a marker inside a string or docstring isn't one. A file that doesn't tokenize falls back to
    whole lines."""
    lines = source.splitlines()
    comments: dict[int, str] = {}
    code = {n: text for n, text in enumerate(lines, 1)}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                comments[tok.start[0]] = tok.string
                text = code[tok.start[0]]
                code[tok.start[0]] = text[: tok.start[1]]
            elif tok.type == tokenize.STRING or tok.type in FSTRING_TOKENS:
                for n in range(tok.start[0], tok.end[0] + 1):
                    text = code.get(n, "")
                    a = tok.start[1] if n == tok.start[0] else 0
                    b = tok.end[1] if n == tok.end[0] else len(text)
                    code[n] = text[:a] + " " * (b - a) + text[b:]
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return {n: (text, text) for n, text in enumerate(lines, 1)}
    return {n: (comments.get(n, ""), code[n]) for n in code}


def yaml_comment(text: str) -> str:
    """The comment on a YAML line: from a `#` that starts the line or follows a space, outside quotes."""
    quote = ""
    for i, ch in enumerate(text):
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"" and (i == 0 or text[i - 1] in " \t:[{,-"):
            quote = ch
        elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[i:]
    return ""


def _marker_problems(where: str, comment: str, markers) -> list[str]:
    problems = []
    for name, marker in markers:
        m = marker.search(comment)
        if m and markers is COMMENT_MARKERS and set(re.findall(r"[A-Z]+\d+", m.group(0).upper())) == {"E402"}:
            continue  # an import after `sys.path.insert`: this repo's idiom, not a silenced failure
        if m and not _has_reason(comment[m.end() :]):
            problems.append(
                f"{where}: `{name}` needs a reason on the same line, e.g. `{name}  (<why it can't be fixed>)`"
            )
    return problems


def _call(source: str, parsed: dict[int, tuple[str, str]], number: int, col: int) -> ast.Call | None:
    """The call whose name ends at (number, col), read over as many lines as its brackets span, so a
    skip a formatter wrapped (`skipIf(\n    cond, "why"\n)`) reads whole. Brackets are counted on
    the code with strings blanked, so a "(" inside a string doesn't count. None when there is no
    call there, or it doesn't parse."""
    lines = source.splitlines()
    text, depth, opened = "", 0, False
    for n in range(number, min(number + 40, len(lines) + 1)):
        raw, code = lines[n - 1], parsed.get(n, ("", lines[n - 1]))[1]
        start = col if n == number else 0
        for i in range(start, len(raw)):
            ch = code[i] if i < len(code) else " "
            if not opened and not ch.isspace() and ch != "(":
                return None  # `@unittest.skip` with no call
            if ch in "([{":
                depth, opened = depth + 1, True
            elif ch in ")]}":
                depth -= 1
            if opened:
                text += raw[i] if i < len(code) else ""
            if opened and depth == 0:
                try:
                    node = ast.parse("f" + text, mode="eval").body
                except SyntaxError:
                    return None
                return node if isinstance(node, ast.Call) else None
        text += "\n" if opened else ""
    return None


def _reason(call: ast.Call | None, position: int) -> bool:
    """The call passes a reason string with a word in it, at that position or as reason=."""
    if call is None:
        return False
    arg = next((k.value for k in call.keywords if k.arg == "reason"), None)
    if arg is None and len(call.args) > position:
        arg = call.args[position]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return _has_reason(arg.value)
    if isinstance(arg, ast.JoinedStr):
        return _has_reason(
            "".join(v.value for v in arg.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
        )
    return False


def silence_problems(lines: list[tuple[str, int, str]], sources: dict[str, str]) -> list[str]:
    """Problems in the added lines of Python and YAML files; sources maps each Python path to its
    text at head (a YAML line is read on its own)."""
    problems, parsed = [], {}
    for path, number, text in lines:
        if path.startswith("plugins/"):  # copies `plugin` writes
            continue
        if path.endswith(YAML_SUFFIXES):
            problems += _marker_problems(f"{path}:{number}", yaml_comment(text), YAML_MARKERS)
            continue
        if not path.endswith(".py"):
            continue
        if path not in parsed:
            parsed[path] = split_lines(sources.get(path, ""))
        comment, code = parsed[path].get(number, (text, text))
        where = f"{path}:{number}"
        problems += _marker_problems(where, comment, COMMENT_MARKERS)
        if path in sources:
            source, at, lines_of = sources[path], number, parsed[path]
        else:  # no text at head: read the added line alone
            source, at = text + "\n", 1
            lines_of = split_lines(source)
        if m := SKIP_COND.search(code):
            if not _reason(_call(source, lines_of, at, m.end()), 1):
                problems.append(f"{where}: `{m.group(1)}` needs a reason string after its condition")
        elif m := SKIP.search(code):
            name = next(g for g in m.groups() if g)
            if not _reason(_call(source, lines_of, at, m.end()), 0):
                problems.append(f'{where}: `{name}` needs a reason string, e.g. `{name}("<why>")`')
    return problems


def head_sources(head: str, lines: list[tuple[str, int, str]]) -> dict[str, str]:
    return {
        path: git("show", f"{head}:{path}")
        for path in sorted({p for p, _, _ in lines})
        if path.endswith(".py") and not path.startswith("plugins/")
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--base", required=True, help="the branch or commit the PR merges into")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--no-changelog", action="store_true", help="the PR has the no-changelog label")
    ap.add_argument("--risk-high", action="store_true", help="the PR has the risk:high label")
    args = ap.parse_args(argv)
    try:
        added = added_lines(args.base, args.head)
        files = changed(args.base, args.head)
        problems = (
            release_problems(files, args.no_changelog)
            + risk_problems(files, args.risk_high)
            + silence_problems(added, head_sources(args.head, added))
        )
    except subprocess.CalledProcessError as e:
        print(f"ERROR git {' '.join(e.cmd[1:])}: {e.stderr.strip()}")
        return 1
    for p in problems:
        print(f"ERROR {p}")
    print("FAILED" if problems else "OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
