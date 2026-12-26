#!/usr/bin/env python3
"""The pull request comment the check action posts (#326): `brainrc check`'s drift and the
permission changes between the base branch's brainrc.lock and the PR's, as one Markdown body.

Usage: python3 scripts/check_comment.py --head-lock brainrc.lock [--base-lock FILE]
           --output FILE --exit N [--sha SHA] [--path DIR]
       python3 scripts/check_comment.py --print-marker [--path DIR]

--base-lock names where the base branch's lock was written; a missing file there means the base
has no lock, so every permission in the PR's lock is listed as added. Leave it out when the base
couldn't be read at all, and no permission table is shown.

Prints the body. Its first line is the marker for --path (the folder checked, from the
repository's root), which the action looks for to update its own comment in place instead of
adding another; two copies of the action on different folders keep a comment each. Prints nothing when there's nothing to say and --always isn't
given, so a clean PR gets no comment.
"""

from __future__ import annotations

import argparse
import posixpath
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brainrc import lock, permissions  # noqa: E402
from brainrc.config import ConfigError  # noqa: E402


def marker(path: str = ".") -> str:
    """The first line of the comment for the folder at path, from the repository's root."""
    folder = posixpath.normpath(path.strip().replace("\\", "/") or ".")
    return f"<!-- brainrc-check {folder.replace('--', '-%2D')} -->"  # `--` would end the HTML comment


MARKER = marker()
MAX_LINES = 50  # a long drift list is cut, with the rest in the job's log


NO_LOCK = {"packs": {}}  # a base branch without brainrc.lock: every pack in the PR's lock is new


def _lock(path: str | None, notes: list[str], where: str) -> dict | None:
    """The lock at path, read as brainrc reads it; None (with a note) when it can't be."""
    if not path:
        return None
    try:
        return lock.loads(Path(path).read_bytes().decode("utf-8"), where)
    except (OSError, UnicodeDecodeError, ConfigError) as e:
        notes.append(f"couldn't read {where}: {e}")
        return None


def _base(path: str | None, notes: list[str]) -> dict | None:
    if path and not Path(path).exists():
        return NO_LOCK
    return _lock(path, notes, "the base branch's brainrc.lock")


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("`", "'")


def render(
    output: str,
    code: int,
    base: dict | None,
    head: dict | None,
    sha: str = "",
    always: bool = False,
    problems: list[str] | None = None,
    mark: str = MARKER,
) -> str:
    """base: the base branch's lock, NO_LOCK when it has none, None when unknown. head: the PR's."""
    drift = [line for line in output.splitlines() if line.startswith(("DRIFT ", "ERROR "))]
    notes = (problems or []) + [line[5:] for line in output.splitlines() if line.startswith("NOTE ")]
    changes = permissions.diff(base, (head or {}).get("packs", {})) if base is not None and head is not None else []
    if code == 0 and not changes and not problems and not always:
        return ""
    title = (
        "in sync with brainrc.lock"
        if code == 0
        else (f"{len(drift)} difference{'s' * (len(drift) != 1)} from brainrc.lock" if drift else "failed")
    )
    parts = [mark, f"### brainrc check: {title}", ""]
    if drift:
        parts += [f"- {_cell(line.split(' ', 1)[1])}" for line in drift[:MAX_LINES]]
        if len(drift) > MAX_LINES:
            parts.append(f"- {len(drift) - MAX_LINES} more in the job's log")
        parts += ["", "Run `brainrc apply` to rewrite the files and relock, then commit both.", ""]
    elif code:
        parts += ["`brainrc check` failed; its output is in the job's log.", ""]
    if notes:
        parts += [f"> {_cell(n)}" for n in notes[:5]] + [""]
    if changes:
        widens = permissions.widens(changes)
        parts += [
            f"#### Permissions this PR {'widens' if widens else 'changes'}",
            "",
            *(
                ["The base branch has no brainrc.lock, so everything the PR's lock grants is new.", ""]
                if base is NO_LOCK
                else []
            ),
            "| Pack | Change | Kind | Entry |",
            "|---|---|---|---|",
        ]
        for key, sign, field, entry in changes:
            wide = permissions._widening(sign, field, entry)
            what = ("added" if sign == "+" else "removed") + (" (widens)" if wide else "")
            parts.append(f"| `{_cell(key)}` | {what} | {permissions.LABEL[field]} | `{_cell(entry)}` |")
        parts.append("")
    if sha:
        parts.append(f"<sub>Updated for {sha[:12]}.</sub>")
    return "\n".join(parts).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--head-lock")
    ap.add_argument("--base-lock")
    ap.add_argument("--output", help="a file holding `brainrc check`'s output")
    ap.add_argument("--exit", type=int, help="`brainrc check`'s exit code")
    ap.add_argument("--path", default=".", help="the folder checked, from the repository's root")
    ap.add_argument("--print-marker", action="store_true", help="print the comment's marker for --path and stop")
    ap.add_argument("--sha", default="")
    ap.add_argument("--always", action="store_true", help="print a body even when all is in sync")
    args = ap.parse_args(argv)
    if args.print_marker:
        print(marker(args.path))
        return 0
    if args.head_lock is None or args.output is None or args.exit is None:
        ap.error("--head-lock, --output and --exit are required")
    output = Path(args.output).read_text(encoding="utf-8", errors="replace")
    problems: list[str] = []
    base = _base(args.base_lock, problems)
    head = _lock(args.head_lock, problems, "this PR's brainrc.lock") if Path(args.head_lock).exists() else None
    print(render(output, args.exit, base, head, args.sha, args.always, problems, marker(args.path)), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
