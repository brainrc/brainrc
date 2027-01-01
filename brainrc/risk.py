"""`brainrc risk` (E35, #417): how much review a change needs, from one table of path classes.

CLASSES below is the only place a path class is defined. `brainrc risk` reads it to grade a diff,
.github/CODEOWNERS lists exactly its high classes (tests/test_risk.py keeps the two in step), the
risk workflow labels and auto-merges pull requests from its verdict, and Gatework sizes runs from
`brainrc risk --json`. `brainrc risk --table --json` prints the table for any other reader.

The levels follow the guard's tiers (docs/guardrails.md): high is like a hard stop, a person always
looks; medium is like tier 2, the usual review; low is like tier 1, routine work that may merge on
green checks. A path gets the highest level of every class it matches, and a path no class matches
is code, medium. Besides paths, a diff is high when it changes a pack's [guard] rules or adds a
credential file the secrets guard knows, and at least medium when it is large, changes dependencies,
adds or changes test code (any file under a test path but the data files in TEST_DATA), changes
docs beyond plain prose (DOC_TEXT, is_prose),
changes, removes, skips or switches off existing tests, or asks for more than a patch release. A
test of a high path is in that path's class. A renamed file counts under its old and its new path.
"""

from __future__ import annotations

import ast
from collections.abc import Sequence, Set
import difflib
import html
import functools
import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import config

LEVELS = ("low", "medium", "high")


@dataclass(frozen=True)
class PathClass:
    name: str
    level: str
    why: str
    patterns: tuple[str, ...]


# Patterns are relative to the repository's root: `*` matches within one path part, a leading `**/`
# matches at any depth, and a trailing `/` matches everything under that folder.
CLASSES = (
    PathClass(
        "hooks",
        "high",
        "hooks and plugins that run on every tool call or commit, and what installs them",
        (
            "**/overrides/*/hooks/",
            "**/overrides/*/plugin.js",
            "**/overrides/*/settings.fragment.json",
            "plugins/*/hooks/",
            ".claude-plugin/",
            ".cursor-plugin/",
            "plugin.json",
            "brainrc/adapters/",
            "brainrc/hookcmd.py",
            "brainrc/settings.py",
            ".githooks/",
            ".husky/",
            "**/.pre-commit-config.yaml",
            "**/.pre-commit-hooks.yaml",
            "**/dot-pre-commit-config.yaml",
            "tests/test_hooks.py",
            "tests/test_windows_hooks.py",
            "tests/test_hook_latency.py",
            "tests/test_adapters.py",
            "tests/test_adapter_goldens.py",
            "tests/test_pack_settings_keys.py",
            "tests/test_import_boundary.py",
        ),
    ),
    PathClass(
        "guard-rules",
        "high",
        "the guard's built-in rules, modes, gate approvals and permissions, and their tests",
        (
            "brainrc/guard.py",
            "brainrc/gate.py",
            "brainrc/permissions.py",
            "rules/30-guardrails.md",
            "rules/40-security.md",
            "tests/guard_cases.py",
            "tests/guard_samples.py",
            "tests/test_guard_rules.py",
            "tests/test_guard_samples.py",
            "tests/test_guard_mode.py",
            "tests/test_gate.py",
            "tests/test_permissions.py",
        ),
    ),
    PathClass(
        "install",
        "high",
        "what installs, updates, verifies and removes packs on a machine, and its tests",
        (
            "brainrc/cli.py",
            "brainrc/plan.py",
            "brainrc/copies.py",
            "brainrc/packs.py",
            "brainrc/plugin.py",
            "brainrc/uninstall.py",
            "brainrc/update.py",
            "brainrc/frozen.py",
            "brainrc/lock.py",
            "brainrc/signing.py",
            "bin/",
            "**/install.sh",
            "**/uninstall.sh",
            "scripts/check_install.py",
            "tests/test_uninstall.py",
            "tests/test_lock.py",
            "tests/test_lockfile_spec.py",
            "tests/test_frozen.py",
            "tests/test_copy_mode.py",
            "tests/test_plan_cases.py",
            "tests/test_npx_shim.py",
            "tests/test_brainrc.py",
            "tests/test_cli_args.py",
            "tests/test_init.py",
        ),
    ),
    PathClass(
        "sources",
        "high",
        "which packs and MCP servers install, and from where, and its tests",
        (
            "brainrc/sources.py",
            "packs.toml",
            "mcp/servers.toml",
            "brainrc/mcp_pins.py",
            "tests/test_mcp_pins.py",
            "tests/test_pins.py",
        ),
    ),
    PathClass(
        "ci-release",
        "high",
        "CI, release and publishing, in this repo and in templates people copy",
        (
            "**/.github/workflows/",
            "**/.github/actions/",
            ".github/scripts/",
            "**/dot-github/",
            "brainrc/release.py",
            "scripts/check_dist.py",
            "scripts/check_pr.py",
            "scripts/homebrew_formula.py",
            "scripts/risk_pr.py",
            "tests/test_release_dist.py",
            "tests/test_homebrew_formula.py",
            "tests/test_validate_pack_action.py",
            "tests/test_check_pr.py",
        ),
    ),
    PathClass(
        "review-rules",
        "high",
        "what decides which changes need a person, and its tests",
        (
            ".github/CODEOWNERS",
            "brainrc/risk.py",
            "scripts/check_test_run.py",
            "tests/test_risk.py",
            "tests/test_risk_pr.py",
            "tests/test_check_test_run.py",
            "tests/test_github_templates.py",
        ),
    ),
    PathClass(
        "secrets",
        "high",
        "secret scanning and tripwires",
        (
            ".gitleaksignore",
            ".gitleaks.toml",
            "scripts/ci_tripwires.py",
            "**/tripwires.toml",
            "tests/test_ci_tripwires.py",
        ),
    ),
    PathClass(
        "pack-schema",
        "high",
        "the pack schema and pack API",
        (
            "docs/schemas/",
            "brainrc/schema.py",
            "brainrc/packapi.py",
            "scripts/pack_api.py",
            "tests/test_pack_schemas.py",
            "tests/test_pack_api.py",
        ),
    ),
    PathClass(
        "dependencies",
        "medium",
        "new or changed dependencies",
        (
            "pyproject.toml",
            "**/requirements*.txt",
            ".github/docs-requirements.txt",
            "**/package.json",
            "**/package-lock.json",
            "**/yarn.lock",
            "**/pnpm-lock.yaml",
            "**/go.mod",
            "**/go.sum",
            "**/Cargo.toml",
            "**/Cargo.lock",
            "**/Gemfile",
            "**/Gemfile.lock",
        ),
    ),
    PathClass(
        "templates",
        "medium",
        "templates that ship in the package or that people copy",
        ("brainrc/_templates/", "examples/pack-template/"),
    ),
    PathClass(
        "docs",
        "low",
        "documentation",
        (
            "docs/",
            "README.md",
            "**/README.md",
            "CHANGELOG.md",
            "CONTRIBUTING.md",
            "CODE_OF_CONDUCT.md",
            "changelog.d/",
            "dev/specs/",
        ),
    ),
    PathClass(
        "tests",
        "low",
        "tests and evals",
        (
            "tests/",
            "test/",
            "**/tests/",
            "evals/",
            "**/evals/",
            "**/test_*.py",
            "**/*_test.py",
            "**/*_test.go",
            "**/*.test.*",
            "**/*.spec.*",
        ),
    ),
    PathClass("examples", "low", "examples", ("examples/",)),
)
DEFAULT = PathClass("code", "medium", "code outside the other classes", ())
LARGE_LINES, LARGE_FILES = 400, 25  # a low diff bigger than either is medium
# Under a test path, only these data files stay low; any other file a diff adds or changes is test code,
# medium (E35: a person reads every test change, so a test can't switch others off and merge
# unreviewed). An allowlist, so a compiled module (.pyc), a binary or a script in an unlisted
# language counts as code.
TEST_DATA = (".json", ".jsonl", ".yaml", ".yml", ".toml", ".md", ".mdc", ".txt", ".csv", ".tsv", ".lock")
TEST_DATA_NAMES = (".cursorrules", ".windsurfrules")
# A line that defines a test, in the languages brainrc's packs cover.
TEST_DEF = re.compile(r"^\s*(?:async\s+)?def test_|^func Test|^\s*(?:it|test)\(")
# A line that skips or narrows tests: unittest, pytest, Go and the JavaScript runners.
TEST_SKIP = re.compile(
    r"unittest\.skip|\bskipTest\(|\bskipIf\(|\bskipUnless\(|\bSkipTest\b|\bexpectedFailure\b"
    r"|pytest\.mark\.(?:skip|xfail)"
    r"|pytest\.(?:skip|xfail)\(|\bt\.Skip(?:f|Now)?\(|\b(?:it|test|describe)\.(?:skip|only|todo)\("
    r"|\bx(?:it|describe|test)\("
)
# A line that patches the test runner, its asserts or a test, or ends the run, which can make every
# test pass or none run. (scripts/check_test_run.py also checks in CI that the run reported them all.)
_RUNNER = r"(?:TestCase|TestResult|TextTestResult|TestSuite|TestLoader|TextTestRunner|TestProgram)"
TEST_PATCH = re.compile(
    r"\bTestCase\.\w+\s*=(?!=)|\.(?:assert\w*|fail\w*|test_\w*|add[A-Z]\w*|wasSuccessful"
    r"|failureException|countTestCases)\s*=(?!=)|(?<!\bself)\.run\s*=(?!=)|\bassert\w*\s*=\s*lambda"
    r"|\bunittest\.[\w.]+\s*=(?!=)|\bAssertionError\s*=(?!=)|\b(?:builtins|__builtins__)\b\s*(?:\.\w+|\[[^]]*\])\s*=(?!=)"
    r"|setattr\([^)]*(?:TestCase|['\"](?:assert|run|fail|test_))|setattr\(\s*(?:builtins|__builtins__|\w*Test\w*)\b"
    r"|\bdelattr\(|^\s*del\b[^#\n]*\b(?:\w*Test\w*|test_\w+)\b|\bglobals\(\)\s*\[[^]]*\]\s*=(?!=)|\bload_tests\b"
    r"|=\s*(?:unittest\.(?:\w+\.)*)?" + _RUNNER + r"\s*(?:#.*)?$|\bimport\b.*\b" + _RUNNER + r"\s+as\b"
    r"|^\s*import\s+unittest\s+as\b|\bos\.(?:_exit|abort)\b|\batexit\b"
    # Reaching the runner's frames or memory, or leaving the process another way.
    r"|\bsys\._getframe\b|\binspect\.(?:currentframe|stack|trace|getouterframes|getinnerframes)\b"
    r"|\.(?:f_back|f_locals|f_globals|tb_frame|gi_frame|cr_frame)\b|\bgc\.get_(?:objects|referrers|referents)\b"
    r"|\bos\.(?:exec\w*|spawn\w*|posix_spawn\w*|fork\w*|kill\w*)\b|\bctypes\b|\b(?:eval|exec)\((?!\))"
    r"|\bgetattr\(\s*(?:os|sys|unittest|builtins|__builtins__)\b(?!\s*,\s*['\"]\w+['\"]\s*[,)])"
    r"|\b__import__\(\s*(?!['\"][\w.]+['\"]\s*\))|\bimport_module\(\s*(?!['\"][\w.]+['\"]\s*\))"
    r"|\.__call__\s*=(?!=)|\b(?:object|type)\.__setattr__\b"
    r"|['\"](?:_exit|abort|_getframe|exec[lv]\w*|spawn[lv]\w*|posix_spawn\w*|fork|kill)['\"]"
    # Changing a result: a test's outcome, or the failures, errors or count of a TestResult.
    r"|\b_outcome\b|\.(?:failures|errors|testsRun|skipped|expectedFailures|unexpectedSuccesses)\b\s*"
    r"(?:[-+*/|&]?=(?!=)|\[[^]]*\]\s*=(?!=)|\.(?:clear|pop|remove|append|extend|insert)\b)"
)
# A call, at import time, that ends the process: sys.exit and the like at a module's or class's top
# level (unittest stops there and the run passes with none of the tests after it).
EXITS = {"sys.exit", "exit", "quit", "os._exit", "os.abort", "os.kill", "unittest.main", "atexit.register"}


@dataclass
class Change:
    path: str
    old: str | None = None  # a rename's old path
    status: str = "M"  # git's A, M, D or R
    added: int = 0
    deleted: int = 0
    binary: bool = False  # git can't count its lines


def _regex(pattern: str) -> re.Pattern[str]:
    anywhere = pattern.startswith("**/")
    body = pattern[3:] if anywhere else pattern
    folder = body.endswith("/")
    out = re.escape(body.rstrip("/")).replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
    return re.compile(("(?:.*/)?" if anywhere else "") + out + ("/.*" if folder else "") + r"\Z")


@functools.cache
def _compiled() -> tuple[tuple[PathClass, tuple[re.Pattern[str], ...]], ...]:
    return tuple((c, tuple(_regex(p) for p in c.patterns)) for c in CLASSES)


def classes_of(path: str) -> list[PathClass]:
    """Every class path matches, or [DEFAULT]."""
    path = PurePosixPath(path.replace("\\", "/")).as_posix().lstrip("/")
    found = [c for c, regexes in _compiled() if any(r.match(path) for r in regexes)]
    return found or [DEFAULT]


def level_of(path: str) -> str:
    return max((c.level for c in classes_of(path)), key=LEVELS.index)


def codeowners_pattern(pattern: str) -> str:
    """The table's pattern as CODEOWNERS writes it: anchored at the root unless it starts with **/."""
    return pattern if pattern.startswith("**/") else "/" + pattern


def high_patterns() -> list[str]:
    return [p for c in CLASSES if c.level == "high" for p in c.patterns]


@functools.cache
def _secrets_guard():
    """The secrets hook, for its list of credential files (one list, the guard's)."""
    path = config.REPO / "overrides" / "claude" / "hooks" / "guard_secrets.py"
    spec = importlib.util.spec_from_file_location("brainrc_guard_secrets", path)
    assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GitError(Exception):
    pass


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode:
        raise GitError(f"git {' '.join(args)}: {proc.stderr.strip() or proc.returncode}")
    return proc.stdout


def _show(cwd: Path, rev: str | None, path: str) -> str | None:
    """path's text at rev (the working tree with None), or None when it isn't there."""
    if rev is None:
        try:
            return (cwd / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
    try:
        return _git(cwd, "show", f"{rev}:{path}")
    except GitError:
        return None


def default_base(cwd: Path) -> str:
    for ref in ("origin/HEAD", "origin/main", "main"):
        try:
            _git(cwd, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
            return ref
        except GitError:
            continue
    raise GitError("no origin/HEAD, origin/main or main to compare with; pass --base")


def diff(cwd: Path, base: str, head: str | None) -> tuple[list[Change], str, str]:
    """The changes from the merge base of base and head (the working tree with None) to head, and the
    unified diff text with no context. With no head, untracked files count as added."""
    start = _git(cwd, "merge-base", base, head or "HEAD").strip()
    span = [start] + ([head] if head else [])
    by_path: dict[str, Change] = {}
    parts = _git(cwd, "diff", "--name-status", "-M", "-z", *span).split("\0")
    i = 0
    while i < len(parts) and parts[i]:
        status = parts[i][0]
        if status in "RC":
            by_path[parts[i + 2]] = Change(parts[i + 2], parts[i + 1], status)
            i += 3
        else:
            by_path[parts[i + 1]] = Change(parts[i + 1], None, status)
            i += 2
    parts = _git(cwd, "diff", "--numstat", "-M", "-z", *span).split("\0")
    i = 0
    while i < len(parts) and parts[i]:
        added, deleted, name = parts[i].split("\t", 2)
        if not name:  # a rename: its old and new paths follow
            name, i = parts[i + 2], i + 3
        else:
            i += 1
        if name in by_path:
            by_path[name].added = int(added) if added.isdigit() else 0  # "-" for a binary file
            by_path[name].binary = not added.isdigit()
            by_path[name].deleted = int(deleted) if deleted.isdigit() else 0
    if head is None:
        for name in _git(cwd, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
            if name:
                by_path[name] = Change(name, None, "A", len((_show(cwd, None, name) or "").splitlines()))
    text = _git(cwd, "diff", "-U0", "-M", *span)
    return sorted(by_path.values(), key=lambda c: c.path), text, start


def is_test(path: str) -> bool:
    return "tests" in {cls.name for cls in classes_of(path)}


def is_test_data(path: str) -> bool:
    """A data file under a test path (a fixture that isn't code): the only kind a diff adds at low."""
    name = PurePosixPath(path).name.lower()
    return name.endswith(TEST_DATA) or name in TEST_DATA_NAMES


def pure_rename(c: Change) -> bool:
    """A rename that keeps every line and the file's type (its suffix): it adds no code."""
    return (
        c.status == "R"
        and c.old is not None
        and not (c.added or c.deleted or c.binary)
        and PurePosixPath(c.old).suffix.lower() == PurePosixPath(c.path).suffix.lower()
    )


# Docs stay low only while a diff changes plain prose in them: code, commands, config, links and
# HTML are what people copy and run, in any form a list of fence labels would miss (an indented
# block, a blockquote, inline code, <pre>, a URL). So it's an allowlist: a docs file that isn't
# Markdown or an image is medium, and so is any Markdown line a diff adds or takes out that isn't
# plain prose. Changelog fragments and run records may name things in `inline code`.
DOC_TEXT = (".md", ".mdx", ".markdown")
DOC_IMAGES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico")
DOC_INLINE_CODE_OK = ("changelog.d/", "dev/specs/")


def is_doc(path: str) -> bool:
    """A path whose only class is docs (a README in a high folder takes that folder's class)."""
    return {cls.name for cls in classes_of(path)} == {"docs"}


# A URL with or without a scheme (`www.`, a leading `//`, or host.tld/path), and the commands people
# paste from docs: fetching or piping into a shell, sudo, and package installs.
DOC_URL = re.compile(r"://|\bwww\.|(?:^|[\s(<\[:'\"=])//\w|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}/\S", re.I)
# Commands in prose, as a class rather than a list of examples (case-sensitive, as shells are):
# - a program that is only ever a command (fetchers, sudo, package managers, containers) followed by
#   any argument that isn't an English word like "is", "or" or "to";
# - a program that is also an English word (go, make, git, ...) followed by one of its subcommands;
# - an interpreter or shell followed by an option or a script, or a script file of a shell;
# - a path to run (./x), sourcing a file, a pipe into a shell, an option (-x, --flag), a `$ ` prompt
#   or an environment assignment.
_ONLY_COMMANDS = (
    r"curl|wget|iwr|irm|iex|sudo|doas|pip[\d.]*|pipx|uv|uvx|poetry|pdm|conda|mamba|micromamba|"
    r"pixi|npm|npx|pnpm|pnpx|yarn|corepack|bunx|brew|apt|apt-get|dpkg|dnf|yum|zypper|pacman|apk|"
    r"flatpak|nix-env|choco|winget|scoop|rustup|docker|podman|nerdctl|kubectl|terraform|cmake|"
    r"pwsh|powershell|deno|gh"
)
_ENGLISH = (
    r"(?:is|are|was|were|be|or|and|nor|but|the|a|an|to|in|on|of|for|with|as|at|by|from|if|when|not|"
    r"has|have|had|will|can|may|might|must|should|would|could|does|do|did|also|then|itself|it|its|"
    r"that|this|which|who|you|your|users?|so|than|too|alone|only|first|here|there|now)\b"
)
# Programs that install or fetch: a backtick before one doesn't make it inline code to copy safely.
_INSTALLERS = (
    r"curl|wget|iwr|irm|iex|sudo|doas|pip[\d.]*|pipx|uv|uvx|poetry|pdm|conda|mamba|micromamba|"
    r"pixi|npm|npx|pnpm|pnpx|yarn|corepack|bunx|brew|apt|apt-get|dpkg|dnf|yum|zypper|pacman|apk|"
    r"flatpak|nix-env|choco|winget|scoop|rustup"
)
_INSTALLS = (
    r"(?:go\s+(?:get|install)|cargo\s+(?:install|binstall)|gem\s+install|bun\s+(?:install|i|add|x)|"
    r"asdf\s+(?:install|plugin)|nvm\s+install|mise\s+(?:use|install)|fnm\s+install|volta\s+install|"
    r"helm\s+install|snap\s+install|git\s+clone|composer\s+(?:require|global)|dotnet\s+tool)\b"
)
_SUBCOMMANDS = (
    r"go\s+(?:get|install|run|build|mod|generate)|make\s+(?:install|all|build|test|setup|deps)|"
    r"git\s+(?:clone|pull|fetch|checkout|switch|apply|am|submodule|config|remote|reset|push|"
    r"cherry-pick)|cargo\s+(?:install|binstall|run|add|build)|gem\s+install|bundle\s+(?:install|exec)|"
    r"bun\s+(?:install|i|add|x|run|create|upgrade)|asdf\s+(?:install|plugin|global|local|set)|"
    r"nvm\s+(?:install|use|alias)|mise\s+(?:use|install|exec|run|x)|fnm\s+(?:install|use)|"
    r"volta\s+(?:install|pin)|"
    r"helm\s+(?:install|upgrade|repo)|snap\s+install|nix\s+(?:run|shell|profile|develop)|"
    r"composer\s+(?:require|install|global)|dotnet\s+(?:tool|add|run)|claude\s+(?:mcp|plugin|config)|"
    r"codex\s+(?:mcp|exec)|brainrc\s+(?:add|apply|init|update|uninstall|install|status|doctor|"
    r"validate|check|gate|guard|risk|search|audit|migrate|scope|tokens)\b|just\s+[a-z][\w-]*\s*$|chmod\s+\+?\w|eval\s+[\"'$`(]|exec\s+[\"'$`(]"
)
DOC_COMMAND = re.compile(
    rf"(?:^|[\s(\[:;|&]|\$\()(?:(?:{_ONLY_COMMANDS})\s+(?:(?!{_ENGLISH})[-\w@./~$\"'=:+]|{_ENGLISH}@)"
    rf"|{_SUBCOMMANDS})"
    r"|(?:^|[\s(\[:;|&])(?:(?:ba|z|da|k|fi|c|tc)?sh|python[\d.]*|py|node|ruby|perl|php|bun)\s+"
    r"(?:-\w|\S+\.\w+\b|\S*/)"
    r"|\S+\.(?:sh|bash|zsh|fish|ps1|psm1|bat|cmd|command|exe|msi|pkg|dmg|AppImage)\b"
    r"|\brun\s+setup\.py\b|\bsetup\.py\s+(?:install|develop|build|sdist|bdist\w*|egg_info)\b"
    r"|\|\s*(?:sudo\s+)?\w*sh\b"
    r"|(?:^|\s)\.{1,2}/\w|(?:^|\s)(?:source|\.)\s+(?:~|\.|\S+\.(?:sh|bash|zsh|env|rc|ps1)\b)"
    r"|(?:^|\s)-{1,2}[a-z][\w-]*(?:=\S*)?(?=[\s,.;)]|$)|(?:^|\s)\$\s+\w|\b[A-Z][A-Z0-9_]+=\S"
    r"|\bInvoke-(?:WebRequest|RestMethod|Expression)\b"
)
# In a changelog fragment, where inline code is fine, a backtick still doesn't hide an installer, a
# fetcher or an eval: the fragment is folded into CHANGELOG.md for users to read. A run folder in
# dev/specs/ records commands that ran, so it isn't held to this.
DOC_TICKED = re.compile(
    rf"`(?:(?:{_INSTALLERS})\s+(?:(?!{_ENGLISH})[-\w@./~$\"'=:+]|{_ENGLISH}@)|{_INSTALLS}|(?:eval|exec)\s+\S)"
)
DOC_TICKED_OK = ("dev/specs/",)
# Any mix of blockquote markers and list markers (each with its space), in any order: what CommonMark
# strips before it measures a line's indent, so `- >     cmd` and `1. -     cmd` are indented code too.
_PREFIX = re.compile(r"^(?:[ ]{0,3}(?:>[ ]?|(?:[-*+]|\d{1,9}[.)])[ ]))*")


def _indent(line: str) -> int:
    """The indent of a Markdown line's content, after its blockquote and list markers."""
    expanded = line.expandtabs(4)
    rest = expanded[_PREFIX.match(expanded).end() :]  # pyright: ignore[reportOptionalMemberAccess] - typed in #486
    return len(rest) - len(rest.lstrip(" ")) if rest.strip() else 0


# Markup or a quote at the edge of a word (`**uvx**`, `*pip*`, `"uvx ...`) reads as a space, and
# markup inside one (`p**ip**`, `pi*p*`, `p~~i~~p`) and a character reference (`&#112;ip`) read as what
# they stand for, so a command they dress stays one (#491). A capital that starts a command's name
# (`Pip install`, which runs on macOS and Windows) reads as a small letter, but only before a flag, a
# path or an install-style subcommand: "Terraform state lives in S3" stays prose.
_DRESS = re.compile(r"(?<![\w*_\"'])[*_\"']+|[*_\"']+(?![\w*_\"'])")
_INSIDE = re.compile(r"(?<=\w)(?:\*+|_+|~~)(?=\w)|(?<=\w)~~|~~(?=\w)")
_REFERENCE = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")
_CAPITAL = re.compile(
    rf"\b(?:{_ONLY_COMMANDS}|go|make|git|cargo|gem|bundle|bun|asdf|nvm|mise|fnm|volta|helm|snap|nix|"
    r"composer|dotnet)\b(?=\s+(?:-|[~./]|\S*/|(?:install|binstall|i|add|get|clone|require|x|exec|dlx|"
    r"create|upgrade|tap|use|tool|global|run)\b))",
    re.IGNORECASE,
)


def _undressed(text: str) -> tuple[str, list[int]]:
    """The text with its markup read through, and where each of its characters was in the text."""
    out, at, i = [], [], 0
    for m in re.finditer(f"{_INSIDE.pattern}|{_REFERENCE.pattern}", text):
        out.append(text[i : m.start()])
        at.extend(range(i, m.start()))
        if m.group(0).startswith("&"):
            ch = html.unescape(m.group(0))
            if ch != m.group(0):
                out.append(ch)
                at.extend([m.start()] * len(ch))
        i = m.end()
    out.append(text[i:])
    at.extend(range(i, len(text)))
    plain = _DRESS.sub(lambda m: " " * len(m.group(0)), "".join(out))
    plain = _CAPITAL.sub(lambda m: m.group(0).lower() if m.group(0)[:1].isupper() else m.group(0), plain)
    return plain, at


def _commands(text: str) -> list[tuple[int, int]]:
    """Where the commands in a text are, as (start, end) in the text."""
    spans = [m.span() for m in DOC_COMMAND.finditer(text)]
    plain, at = _undressed(text)
    at.append(len(text))
    return spans + [
        (at[a], at[b - 1] + 1 if b > a else at[a]) for a, b in (m.span() for m in DOC_COMMAND.finditer(plain))
    ]


def is_prose(line: str, inline_code: bool = False, ticked: bool = True) -> bool:
    """A Markdown line with nothing to copy and run: no code (a fence, an indented block or, unless
    inline_code, a backtick), no HTML tag, no URL and no command; with ticked, no inline code that
    starts with an installer, a fetcher or an eval either."""
    if not line.strip():
        return True
    if _indent(line) >= 4:
        return False
    if "```" in line or "~~~" in line or ("`" in line and not inline_code):
        return False
    if ticked and (DOC_TICKED.search(line) or DOC_TICKED.search(_undressed(line)[0])):
        return False
    return not (re.search(r"<[A-Za-z/!?]", line) or DOC_URL.search(line) or _commands(line))


# A list item or a heading starts a paragraph of its own, in a blockquote too.
_QUOTE = re.compile(r"(?:[ ]{0,3}>[ ]?)*")
_NEW_BLOCK = re.compile(r"^(?:[ ]{0,3}>[ ]?)*(?:\s*(?:[-*+]|\d{1,9}[.)])\s|[ ]{0,3}#)")


def wrapped_command(lines: list[str], code: set[int], k: int, seen: dict | None = None) -> bool:
    """Line k is part of a command its paragraph (the non-blank lines around it, outside code blocks)
    holds across a line break: "Then run uvx" and "brainrc-cli status" on the next (#491)."""
    if k in code or not lines[k].strip():
        return False

    def joins(i: int) -> bool:  # line i continues the one above: not blank, code, a list item or a heading
        return bool(lines[i].strip()) and i not in code and not _NEW_BLOCK.match(lines[i])

    first, last = k, k
    while first > 0 and joins(first) and lines[first - 1].strip() and first - 1 not in code:
        first -= 1
    while last + 1 < len(lines) and joins(last + 1):
        last += 1
    if first == last:
        return False
    # each line after the first without its blockquote markers (`> `), so a quoted paragraph joins too
    parts = [lines[first]] + [line[_QUOTE.match(line).end() :] for line in lines[first + 1 : last + 1]]  # pyright: ignore[reportOptionalMemberAccess] - the pattern matches every string
    start = sum(len(part) + 1 for part in parts[: k - first])
    end = start + len(parts[k - first])
    if seen is None:
        seen = {}
    if (first, last) not in seen:  # a paragraph is read once, not once per line of it
        seen[(first, last)] = _commands(" ".join(parts))
    return any(a < end and b > start for a, b in seen[(first, last)])


_FENCE = re.compile(_PREFIX.pattern + r"[ ]{0,3}(`{3,}|~{3,})(.*)$")


def code_lines(text: str | None) -> set[int]:
    """The 0-based numbers of a Markdown text's lines inside a code block: a fence of any label (in a
    blockquote or a list item too), its fence lines, or an indented block."""
    lines, found, fence = (text or "").splitlines(), set(), ""
    for i, line in enumerate(lines):
        m = _FENCE.match(line) if _indent(line) <= 3 else None  # indented 4+, a fence line is code
        if fence:
            found.add(i)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip():
                fence = ""
        elif m:
            fence = m.group(1)
            found.add(i)
        elif _indent(line) >= 4:
            found.add(i)
    return found


def doc_code(cwd: Path, start: str, head: str | None, changes: list[Change]) -> list[str]:
    """The low Markdown files in which a diff adds or takes out a line that isn't plain prose, a line
    that holds part of a command wrapped across lines of its paragraph, or any line inside a code
    block of the old or the new text. Each file is compared whole (difflib),
    so a path git would quote and an edit inside an existing block both count."""
    found: list[str] = []
    for c in changes:
        if level_of(c.path) != "low" or not c.path.lower().endswith(DOC_TEXT):
            continue
        old = (_show(cwd, start, c.old or c.path) if c.status != "A" else None) or ""
        new = (_show(cwd, head, c.path) if c.status != "D" else None) or ""
        a, b = old.splitlines(), new.splitlines()
        code_a, code_b = code_lines(old), code_lines(new)
        inline, ticked = c.path.startswith(DOC_INLINE_CODE_OK), not c.path.startswith(DOC_TICKED_OK)
        seen_a: dict = {}
        seen_b: dict = {}
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if op == "equal":
                continue
            if any(
                i in code_a or not is_prose(a[i], inline, ticked) or wrapped_command(a, code_a, i, seen_a)
                for i in range(i1, i2)
            ) or any(
                j in code_b or not is_prose(b[j], inline, ticked) or wrapped_command(b, code_b, j, seen_b)
                for j in range(j1, j2)
            ):
                found.append(c.path)
                break
    return found


def _diff_lines(text: str):
    """(path, sign, line, new line number or None) for each line a `-U0` diff adds (+) or removes (-)."""
    old = new = None
    in_hunk, n = False, 0
    for line in text.splitlines():
        if line.startswith("diff --git"):
            old = new = None
            in_hunk = False
        elif not in_hunk and line.startswith("--- "):
            old = line[6:] if line.startswith("--- a/") else None
        elif not in_hunk and line.startswith("+++ "):
            new = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            in_hunk = True
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            n = int(m.group(1)) if m else 0
        elif in_hunk and line[:1] == "+":
            yield new or old, "+", line[1:], n
            n += 1
        elif in_hunk and line[:1] == "-":
            yield new or old, "-", line[1:], None


def removed_tests(text: str) -> int:
    """How many more test definitions the diff takes out than it puts in."""
    net = sum(1 if sign == "-" else -1 for _, sign, line, _ in _diff_lines(text) if TEST_DEF.search(line))
    return max(net, 0)


def skipped_tests(text: str) -> int:
    """How many more lines that skip, narrow or patch out tests the diff puts into test files than it
    takes out."""
    net = sum(
        1 if sign == "+" else -1
        for path, sign, line, _ in _diff_lines(text)
        if path and is_test(path) and (TEST_SKIP.search(line) or TEST_PATCH.search(line))
    )
    return max(net, 0)


def _call_name(node: ast.AST) -> str:
    return ast.unparse(node.func) if isinstance(node, ast.Call) else ""


def import_exits(text: str | None) -> int:
    """How many places in a Python test file end the process at import: an exit call (or a call of a
    function of the file that exits) at module or class level, outside `if __name__ == "__main__":`."""
    try:
        tree = ast.parse(text or "")
    except (SyntaxError, ValueError):
        return 0  # an import error fails the run on its own

    def exits(node: ast.AST) -> bool:
        return any(
            _call_name(n) in EXITS
            or (
                isinstance(n, ast.Raise)
                and n.exc is not None
                and re.match(r"(?:SystemExit|KeyboardInterrupt)\b", ast.unparse(n.exc))
            )
            for n in ast.walk(node)
        )

    stoppers = {f.name for f in tree.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and exits(f)}
    found = 0

    def visit(body: list[ast.stmt]) -> None:
        nonlocal found
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if isinstance(stmt, ast.If) and "__main__" in ast.unparse(stmt.test):
                continue
            if isinstance(stmt, (ast.ClassDef, ast.If, ast.For, ast.While, ast.With, ast.Try)):
                for name in ("body", "orelse", "finalbody"):
                    visit(getattr(stmt, name, []))
                for handler in getattr(stmt, "handlers", []):
                    visit(handler.body)
                parts = [getattr(stmt, f) for f in ("test", "iter", "items") if hasattr(stmt, f)]
                found += any(exits(p) for p in parts if isinstance(p, ast.AST))
                continue
            found += exits(stmt) or any(_call_name(n) in stoppers for n in ast.walk(stmt))

    visit(tree.body)
    return found


def shadowed_tests(text: str | None) -> int:
    """How many tests a Python file defines again under a name it already used, so only the last one
    runs: a second `def test_x` (or `test_x = ...`) in a class, or a second top-level class or test."""
    seen: set[tuple[str | None, str]] = set()
    dups, cls, body = 0, None, None
    for line in (text or "").splitlines():
        indent = len(line) - len(line.lstrip())
        if not line.strip() or line.lstrip().startswith(("#", "@")):
            continue
        if indent == 0:
            m = re.match(r"(?:class|(?:async\s+)?def)\s+(\w+)|(\w+)\s*=(?!=)", line)
            name = m and (m.group(1) or m.group(2))
            cls, body = (name, None) if line.startswith("class") else (None, None)
            key = (None, name)
        else:
            if cls is None:
                continue
            body = body if body is not None else indent
            m = re.match(r"\s*(?:(?:async\s+)?def\s+(test\w*)|(test\w*)\s*=(?!=))", line)
            name = m and indent == body and (m.group(1) or m.group(2))
            key = (cls, name)
        if name and (indent or name.startswith(("test", "Test")) or name.endswith("Test") or line.startswith("class")):
            dups += key in seen
            seen.add(key)  # pyright: ignore[reportArgumentType] - typed in #486
    return dups


def added_returns(text: str) -> dict[str, list[int]]:
    """The new line numbers of each `return` line the diff adds to a test file."""
    found: dict[str, list[int]] = {}
    for path, sign, line, n in _diff_lines(text):
        if sign == "+" and path and is_test(path) and re.match(r"\s*return\b", line):
            found.setdefault(path, []).append(n)  # pyright: ignore[reportArgumentType] - typed in #486
    return found


def returns_in_old_tests(cwd: Path, start: str, head: str | None, change: Change, lines: list[int]) -> bool:
    """True when an added `return` sits in a test function the file already had: it can end that test
    early. A helper's return, or one in a new test, is fine."""
    new = (_show(cwd, head, change.path) or "").splitlines()
    old_tests = set(
        re.findall(r"(?m)^\s*(?:async\s+)?def (test\w*)", _show(cwd, start, change.old or change.path) or "")
    )
    for n in lines:
        if not 0 < n <= len(new):
            return True
        indent = len(new[n - 1]) - len(new[n - 1].lstrip())
        for above in reversed(new[: n - 1]):
            m = re.match(r"(\s*)(?:async\s+)?def (\w+)", above)
            if m and len(m.group(1)) < indent:
                if m.group(2) in old_tests:
                    return True
                break
    return False


def switched_off(cwd: Path, start: str, head: str | None, changes: list[Change]) -> int:
    """How many more import-time exits and shadowed tests the changed Python test files have than
    before."""
    more = 0
    for c in changes:
        if c.status != "D" and c.path.endswith(".py") and is_test(c.path):
            new, old = _show(cwd, head, c.path), _show(cwd, start, c.old or c.path) if c.status != "A" else None
            more += max(import_exits(new) - import_exits(old), 0) + max(shadowed_tests(new) - shadowed_tests(old), 0)
    return more


def same_discovery(old: str, new: str) -> bool:
    """True when a renamed test file stays where the same runner finds it: same folder, same kind of
    test file name."""

    def kind(path: str) -> str | None:
        name = PurePosixPath(path).name
        if re.fullmatch(r"test\w*\.py", name):  # an importable name, or unittest skips it
            return "unittest"
        if name.endswith("_test.go"):
            return "go"
        return "js" if re.search(r"\.(?:test|spec)\.", name) else None

    return (
        is_test(old)
        and is_test(new)
        and PurePosixPath(old).parent == PurePosixPath(new).parent
        and kind(old) is not None
        and kind(old) == kind(new)
    )


def release_bump(cwd: Path, head: str | None, change: Change) -> str | None:
    """A changelog fragment's bump when it is more than a patch (each merge to main releases), read
    as the release reads it."""
    from .release import parse_fragment

    path = PurePosixPath(change.path)
    if change.status == "D" or path.parent.as_posix() != "changelog.d" or path.name == "README.md":
        return None
    try:
        bump = parse_fragment(_show(cwd, head, change.path) or "", change.path)[0]
    except config.ConfigError:
        return "unreadable"
    return None if bump == "patch" else bump


def guard_rules_changed(cwd: Path, start: str, head: str | None, change: Change) -> bool:
    """True when a pack.toml's [guard] rules differ between start and head, or can't be read."""

    def guard(text: str | None) -> object:
        return tomllib.loads(text).get("guard") if text is not None else None

    try:
        return guard(_show(cwd, start, change.old or change.path)) != guard(_show(cwd, head, change.path))
    except tomllib.TOMLDecodeError:
        return True


def assess(
    changes: list[Change],
    *,
    guard_files: Sequence[str] = (),
    removed: int = 0,
    skipped: int = 0,
    bumps: dict[str, str] | None = None,
    returns: Set[str] = frozenset(),
    sized: bool = True,
    doc_code: Sequence[str] = (),
) -> dict:
    """The verdict for these changes: {level, reasons: [{level, class, why, paths}], size}."""
    reasons: dict[str, dict] = {}

    def add(level: str, name: str, why: str, path: str) -> None:
        r = reasons.setdefault(name, {"level": level, "class": name, "why": why, "paths": []})
        if path not in r["paths"]:
            r["paths"].append(path)

    edits = "changes, moves or takes out lines of existing tests"
    for c in changes:
        for path in filter(None, (c.old, c.path)):
            for cls in classes_of(path):
                add(cls.level, cls.name, cls.why, path)
            if c.status != "D" and _secrets_guard().is_secret_file(path):
                add("high", "credential-file", "a file the secrets guard treats as a credential", path)
        if c.status == "D" and is_test(c.path):
            add("medium", "deleted-tests", "deletes test files", c.path)
        elif c.old and c.status == "R" and (is_test(c.old) or is_test(c.path)) and not same_discovery(c.old, c.path):
            add("medium", "edits-tests", edits, c.old)  # a move can take a test out of discovery
        elif is_test(c.path) and (c.deleted or (c.status in ("M", "R") and c.path in returns)):
            add("medium", "edits-tests", edits, c.path)
        if c.status != "D" and is_test(c.path) and not is_test_data(c.path) and not pure_rename(c):
            add("medium", "test-code", "adds or changes test code, which a person reads (low is test data)", c.path)
        if (
            c.status != "D"
            and is_doc(c.path)
            and not c.path.lower().endswith(DOC_TEXT + DOC_IMAGES)
            and not pure_rename(c)
        ):
            add("medium", "doc-files", "adds or changes a docs file that isn't Markdown or an image", c.path)
    for path in guard_files:
        add("high", "pack-guard-rules", "changes a pack's [guard] rules", path)
    for path in doc_code:
        add(
            "medium",
            "doc-code",
            "changes docs beyond plain prose: code, commands, config, links or HTML that people copy",
            path,
        )
    for path, bump in (bumps or {}).items():
        add("medium", "release-bump", "a changelog fragment asks for more than a patch release", f"{path} ({bump})")
    if skipped:
        reasons["skipped-tests"] = {
            "level": "medium",
            "class": "skipped-tests",
            "why": f"adds {skipped} place(s) that skip, narrow, patch out or stop tests",
            "paths": [],
        }
    if removed:
        reasons["removed-tests"] = {
            "level": "medium",
            "class": "removed-tests",
            "why": f"takes out {removed} more test definition(s) than it adds",
            "paths": [],
        }
    size = {"files": len(changes), "added": sum(c.added for c in changes), "deleted": sum(c.deleted for c in changes)}
    lines = size["added"] + size["deleted"]
    if size["files"] > LARGE_FILES or (sized and lines > LARGE_LINES):
        reasons["large"] = {
            "level": "medium",
            "class": "large",
            "why": f"{lines} changed lines in {size['files']} files "
            f"(low stops at {LARGE_LINES} lines and {LARGE_FILES} files)",
            "paths": [],
        }
    ordered = sorted(reasons.values(), key=lambda r: -LEVELS.index(r["level"]))
    level = ordered[0]["level"] if ordered else "low"
    return {"level": level, "reasons": ordered, "size": size}


def check(cwd: Path, base: str | None = None, head: str | None = None) -> dict:
    base = base or default_base(cwd)
    changes, text, start = diff(cwd, base, head)
    guard_files = [
        c.path
        for c in changes
        if PurePosixPath(c.path).name == "pack.toml" and guard_rules_changed(cwd, start, head, c)
    ]
    bumps = {c.path: bump for c in changes if (bump := release_bump(cwd, head, c))}
    found = added_returns(text)
    returns = {
        c.path
        for c in changes
        if c.status in ("M", "R") and c.path in found and returns_in_old_tests(cwd, start, head, c, found[c.path])
    }

    verdict = assess(
        changes,
        guard_files=guard_files,
        removed=removed_tests(text),
        skipped=skipped_tests(text) + switched_off(cwd, start, head, changes),
        bumps=bumps,
        returns=returns,
        doc_code=doc_code(cwd, start, head, changes),
    )
    return {**verdict, "base": base, "head": head}


def table() -> dict:
    return {
        "levels": list(LEVELS),
        "default": {"class": DEFAULT.name, "level": DEFAULT.level, "why": DEFAULT.why},
        "classes": [{"class": c.name, "level": c.level, "why": c.why, "patterns": list(c.patterns)} for c in CLASSES],
        "large": {"lines": LARGE_LINES, "files": LARGE_FILES},
    }


def _print_verdict(v: dict) -> None:
    print(f"risk: {v['level']}")
    for r in v["reasons"]:
        shown = ", ".join(r["paths"][:4]) + (f" and {len(r['paths']) - 4} more" if len(r["paths"]) > 4 else "")
        print(f"- {r['level']}: {r['class']}, {r['why']}" + (f": {shown}" if shown else ""))
    s = v["size"]
    print(f"size: {s['files']} files, +{s['added']} -{s['deleted']}")


def cmd_risk(paths: list[str], base: str | None, head: str | None, as_json: bool, show_table: bool) -> int:
    if show_table:
        if as_json:
            print(json.dumps(table(), indent=2))
        else:
            for c in CLASSES:
                print(f"{c.level:6}  {c.name}: {c.why}\n        {' '.join(c.patterns)}")
            print(f"{DEFAULT.level:6}  {DEFAULT.name}: {DEFAULT.why}")
        return 0
    if paths and (base or head):
        print("ERROR give paths or --base/--head, not both", file=sys.stderr)
        return 2
    if paths:
        verdict = {**assess([Change(p) for p in paths], sized=False), "base": None, "head": None}
    else:
        try:
            verdict = check(Path.cwd(), base, head)
        except GitError as e:
            print(f"ERROR {e}", file=sys.stderr)
            return 1
    if as_json:
        print(json.dumps(verdict, indent=2))
    else:
        _print_verdict(verdict)
    return 0
