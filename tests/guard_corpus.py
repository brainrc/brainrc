"""The replay corpus (#512): a few hundred ordinary, made-up commands in tests/guard_corpus.json, each
with the decision the guards give it, so a change that moves any of them shows. None comes from
anyone's guard log.

A decision is what the command gets from core's two shell guards together, as a harness that runs
both sees it: "deny" when either denies, else "ask" when either asks, else null (no objection, or an
allow), run in a repository whose origin's default branch isn't recorded, with no pack rules.
tests/test_guard_corpus.py checks them with Claude Code's hooks, and SharedGuardRuleCases
(tests/guard_cases.py) through every harness's guard.

A PR that means to change a decision updates the file and says why in its body:
`python3 tests/guard_corpus.py --write` rewrites the decisions and prints each one that changed.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS = HERE / "guard_corpus.json"
HOOKS = HERE.parent / "overrides" / "claude" / "hooks"


def load() -> list[tuple[str, str | None]]:
    """(command, decision) for each command in the corpus."""
    data = json.loads(CORPUS.read_text(encoding="utf-8"))
    return [(c, d) for c, d in data["commands"]]


def combine(*decisions: str | None) -> str | None:
    """The decision of guards run together: a deny wins, then an ask; an allow is no objection."""
    found = {d for d in decisions if d in ("deny", "ask")}
    return "deny" if "deny" in found else "ask" if found else None


def _module(name: str):
    sys.path.insert(0, str(HOOKS))
    spec = importlib.util.spec_from_file_location(f"{name}_corpus", HOOKS / f"{name}.py")
    assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Judge:
    """Claude Code's two shell guards, run in this process, in a repository of their own."""

    def __init__(self, root: Path):
        home, self.repo = root / "home", root / "repo"
        home.mkdir()
        (self.repo / ".git").mkdir(parents=True)
        (self.repo / ".git" / "config").write_text('[remote "origin"]\n\turl = git@github.com:me/dotfiles.git\n')
        (self.repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        os.environ["BRAINRC_HOME"] = str(home)
        self.outward, self.secrets = _module("guard_outward"), _module("guard_secrets")
        self.conf = {"rules": [], "mode": "balanced"}

    def __call__(self, command: str) -> str | None:
        out = self.outward.assess_bash(command, self.conf, self.repo)
        sec = self.secrets.decide("Bash", {"command": command}, str(self.repo))
        return combine(out[0] if out else None, sec[0] if sec else None)


def changes(judge: Judge) -> list[tuple[str, str | None, str | None]]:
    """(command, the corpus's decision, the guards' decision now) for each command that moved."""
    return [(c, d, got) for c, d in load() if (got := judge(c)) != d]


def main() -> int:
    os.environ.setdefault("BRAINRC_GUARD_LOG", "0")
    with tempfile.TemporaryDirectory() as tmp:
        judge = Judge(Path(tmp).resolve())
        moved = changes(judge)
        if "--write" in sys.argv:
            data = json.loads(CORPUS.read_text(encoding="utf-8"))
            data["commands"] = [[c, judge(c)] for c, _ in load()]
            CORPUS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for command, was, now in moved:
        print(f"{command!r}: {was} -> {now}")
    print(f"{len(moved)} of {len(load())} decisions {'changed' if '--write' in sys.argv else 'differ'}")
    return 1 if moved and "--write" not in sys.argv else 0


if __name__ == "__main__":
    sys.exit(main())
