"""The replay corpus (#512): a few hundred ordinary, made-up commands in tests/guard_corpus.json, each
with the decision the guards give it, so a change that moves any of them shows. None comes from
anyone's guard log.

A decision is what the command gets from core's two shell guards together, as a harness that runs
both sees it: "deny" when either denies, else "ask" when either asks, else "allow" when the outward
guard allows it (a tier 1 step, which skips the harness's own prompt), else null (no objection), in a
repository on main whose origin's default branch isn't recorded, with no pack rules. The git push and
gh pr lines also have a decision on a feature branch with origin's default branch recorded
(`on_a_feature_branch`), where tier 1 applies. tests/test_guard_corpus.py checks both with Claude
Code's hooks, and SharedGuardRuleCases (tests/guard_cases.py) the first through every harness's guard.

The corpus records what the guards do, not what's right: `known_gaps` lists the commands whose
decision is arguably wrong today, so a fix there reads as a fix and not as a regression.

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


STATES = ("commands", "on_a_feature_branch")


def load(state: str = "commands") -> list[tuple[str, str | None]]:
    """(command, decision) for each command in the corpus, in a repository state of STATES."""
    data = json.loads(CORPUS.read_text(encoding="utf-8"))
    return [(c, d) for c, d in data[state]]


def combine(*decisions: str | None) -> str | None:
    """The decision of guards run together: a deny wins, then an ask, then an allow."""
    found = set(decisions)
    return next((d for d in ("deny", "ask", "allow") if d in found), None)


def pushes_and_prs(command: str) -> bool:
    """A command whose decision hangs on the repository: a git push or a gh pr call."""
    return (
        "git push" in command.replace('"', " ") and not command.startswith("git commit") or command.startswith("gh pr")
    )


def _module(name: str):
    sys.path.insert(0, str(HOOKS))
    spec = importlib.util.spec_from_file_location(f"{name}_corpus", HOOKS / f"{name}.py")
    assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Judge:
    """Claude Code's two shell guards, run in this process, in a repository of their own."""

    def __init__(self, root: Path, state: str = "commands"):
        home, self.repo = root / "home", root / "repo"
        home.mkdir()
        git = self.repo / ".git"
        (git / "refs" / "heads").mkdir(parents=True)
        branch = "feat/login" if state == "on_a_feature_branch" else "main"
        (git / "config").write_text(
            '[remote "origin"]\n\turl = git@github.com:me/dotfiles.git\n'
            f'[branch "{branch}"]\n\tremote = origin\n\tmerge = refs/heads/{branch}\n',
            encoding="utf-8",
        )
        (git / "HEAD").write_text(f"ref: refs/heads/{branch}\n", encoding="utf-8")
        if state == "on_a_feature_branch":
            (git / "refs" / "heads" / "feat").mkdir()
            (git / "refs" / "heads" / "feat" / "login").write_text("0" * 40 + "\n", encoding="utf-8")
            (git / "refs" / "remotes" / "origin").mkdir(parents=True)
            (git / "refs" / "remotes" / "origin" / "HEAD").write_text(
                "ref: refs/remotes/origin/main\n", encoding="utf-8"
            )
        os.environ["BRAINRC_HOME"] = str(home)
        self.outward, self.secrets = _module("guard_outward"), _module("guard_secrets")
        self.conf = {"rules": [], "mode": "balanced"}

    def __call__(self, command: str) -> str | None:
        out = self.outward.assess_bash(command, self.conf, self.repo)
        sec = self.secrets.decide("Bash", {"command": command}, str(self.repo))
        return combine(out[0] if out else None, sec[0] if sec else None)


def changes(judge: Judge, state: str = "commands") -> list[tuple[str, str | None, str | None]]:
    """(command, the corpus's decision, the guards' decision now) for each command that moved."""
    return [(c, d, got) for c, d in load(state) if (got := judge(c)) != d]


def main() -> int:
    os.environ.setdefault("BRAINRC_GUARD_LOG", "0")
    write, moved, total = "--write" in sys.argv, [], 0
    data = json.loads(CORPUS.read_text(encoding="utf-8"))
    for state in STATES:
        with tempfile.TemporaryDirectory() as tmp:
            judge = Judge(Path(tmp).resolve(), state)
            moved += [(state, *m) for m in changes(judge, state)]
            total += len(load(state))
            if write:
                names = [c for c, _ in load()] if state == "commands" else [c for c, _ in load() if pushes_and_prs(c)]
                data[state] = [[c, judge(c)] for c in names]
    if write:
        CORPUS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for state, command, was, now in moved:
        print(f"{state}: {command!r}: {was} -> {now}")
    print(f"{len(moved)} of {total} decisions {'changed' if write else 'differ'}")
    return 1 if moved and not write else 0


if __name__ == "__main__":
    sys.exit(main())
