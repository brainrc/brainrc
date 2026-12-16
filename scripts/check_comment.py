#!/usr/bin/env python3
"""The pull request comment the check action posts (#326): `brainrc check`'s drift and the
permission changes between the base branch's brainrc.lock and the PR's, as one Markdown body.

Usage: python3 scripts/check_comment.py --head-lock brainrc.lock [--base-lock FILE]
           --output FILE --exit N [--sha SHA]

Prints the body. Its first line is MARKER, which the action looks for to update its own comment
in place instead of adding another. Prints nothing when there's nothing to say and --always isn't
given, so a clean PR gets no comment.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brainrc import permissions  # noqa: E402

MARKER = "<!-- brainrc-check -->"
MAX_LINES = 50  # a long drift list is cut, with the rest in the job's log


def _lock(path: str | None) -> dict | None:
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("`", "'")


def render(output: str, code: int, base: dict | None, head: dict | None, sha: str = "", always: bool = False) -> str:
    drift = [line for line in output.splitlines() if line.startswith(("DRIFT ", "ERROR "))]
    notes = [line[5:] for line in output.splitlines() if line.startswith("NOTE ")]
    changes = permissions.diff(base, (head or {}).get("packs", {})) if base is not None and head is not None else []
    if code == 0 and not changes and not always:
        return ""
    title = "in sync with brainrc.lock" if code == 0 else (
        f"{len(drift)} difference{'s' * (len(drift) != 1)} from brainrc.lock" if drift else "failed")
    parts = [MARKER, f"### brainrc check: {title}", ""]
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
        parts += [f"#### Permissions this PR {'widens' if widens else 'changes'}", "",
                  "| Pack | Change | Kind | Entry |", "|---|---|---|---|"]
        for key, sign, field, entry in changes:
            wide = permissions._widening(sign, field, entry)
            what = ("added" if sign == "+" else "removed") + (" (widens)" if wide else "")
            parts.append(f"| {_cell(key)} | {what} | {permissions.LABEL[field]} | `{_cell(entry)}` |")
        parts.append("")
    if sha:
        parts.append(f"<sub>Updated for {sha[:12]}.</sub>")
    return "\n".join(parts).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--head-lock", required=True)
    ap.add_argument("--base-lock")
    ap.add_argument("--output", required=True, help="a file holding `brainrc check`'s output")
    ap.add_argument("--exit", type=int, required=True, help="`brainrc check`'s exit code")
    ap.add_argument("--sha", default="")
    ap.add_argument("--always", action="store_true", help="print a body even when all is in sync")
    args = ap.parse_args(argv)
    output = Path(args.output).read_text(encoding="utf-8", errors="replace")
    print(render(output, args.exit, _lock(args.base_lock), _lock(args.head_lock), args.sha, args.always), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
