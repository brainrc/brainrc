#!/usr/bin/env python3
"""Write the contents of the brainrc/check-action repository, the check action as GitHub
Marketplace lists it (#326), for one brainrc release.

Marketplace lists an action only from `action.yml` at a public repository's root, in a repository
that holds little else. So that repository holds examples/check-action rendered for a release:
an action.yml whose one step is brainrc's own `.github/actions/check`, pinned to the release's
commit, plus its README and brainrc's LICENSE. release.yml's `check-action` job runs this and
pushes the result.

Usage: python3 scripts/check_action_repo.py --sha COMMIT --version X.Y.Z --out DIR
       python3 scripts/check_action_repo.py --check   # exit 1 when the template's inputs drift
       python3 scripts/check_action_repo.py --holds-newer DIR --version X.Y.Z
           # exit 0 when DIR's action.yml already pins a later brainrc than X.Y.Z, so a re-run of
           # an older release doesn't put its action.yml over a newer one; 1 otherwise
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TEMPLATE = REPO / "examples" / "check-action"
CORE = REPO / ".github" / "actions" / "check" / "action.yml"
FILES = ("action.yml", "README.md")
SHA = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"\d+\.\d+\.\d+")
PINNED = re.compile(r"^\s+uses: brainrc/brainrc/\.github/actions/check@[0-9a-f]{40} # v(\d+)\.(\d+)\.(\d+)\s*$", re.M)


def render(sha: str, version: str) -> dict[str, str]:
    """name -> text of each file the repository holds, LICENSE included."""
    if not SHA.fullmatch(sha):
        raise ValueError(f"--sha must be a full 40-character commit, not {sha!r}")
    if not VERSION.fullmatch(version):
        raise ValueError(f"--version must be X.Y.Z, not {version!r}")
    out = {name: (TEMPLATE / name).read_text(encoding="utf-8").replace("{{sha}}", sha).replace("{{version}}", version)
           for name in FILES}
    out["LICENSE"] = (REPO / "LICENSE").read_text(encoding="utf-8")
    return out


def inputs(text: str) -> dict[str, str]:
    """An action.yml's inputs and their defaults, read as text: the stdlib has no YAML parser."""
    block = text.split("\ninputs:\n", 1)[1].split("\noutputs:\n", 1)[0]
    return dict(re.findall(r"^  ([\w-]+):\n(?:    .*\n)*?    default: (.*)$", block, re.M))


def drift() -> list[str]:
    """How the template's inputs differ from the core action's, which it passes them to."""
    core, ours = inputs(CORE.read_text(encoding="utf-8")), inputs((TEMPLATE / "action.yml").read_text(encoding="utf-8"))
    problems = [f"input `{k}`: the core action has default {v}, the template {ours.get(k, 'none')}"
                for k, v in core.items() if ours.get(k) != v]
    problems += [f"input `{k}` is in the template but not the core action" for k in ours if k not in core]
    return problems


def pinned(text: str) -> tuple[int, int, int] | None:
    """The brainrc version an action.yml written by render() pins, or None."""
    m = PINNED.search(text)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def holds_newer(folder: Path, version: str) -> bool:
    """True when folder's action.yml pins a later brainrc than version."""
    path = folder / "action.yml"
    was = pinned(path.read_text(encoding="utf-8")) if path.is_file() else None
    return was is not None and was > tuple(int(n) for n in version.split("."))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--sha")
    ap.add_argument("--version")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--check", action="store_true", help="compare the template's inputs with the core action's")
    ap.add_argument("--holds-newer", type=Path, metavar="DIR", help="exit 0 when DIR pins a later brainrc than --version")
    args = ap.parse_args(argv)
    if args.holds_newer:
        if not (args.version and VERSION.fullmatch(args.version)):
            ap.error("--holds-newer needs --version X.Y.Z")
        return 0 if holds_newer(args.holds_newer, args.version) else 1
    if args.check:
        problems = drift()
        for p in problems:
            print(f"examples/check-action/action.yml: {p}")
        return 1 if problems else 0
    if not (args.sha and args.version and args.out):
        ap.error("--sha, --version and --out are required")
    try:
        files = render(args.sha, args.version)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (args.out / name).write_bytes(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
