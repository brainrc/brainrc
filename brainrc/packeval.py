"""`brainrc eval`: a pack's task cases with and without the pack, on a model command (docs/evals.md).

Each case in `<pack>/evals/tasks.toml` is a request and checks on the reply. Every case runs on the
same command twice per run: once with the context a harness loads now (core and the enabled packs,
the pack under test left out), once with the pack added. The report gives each side's success rate,
tokens and cost, and their deltas; `--json` prints the same for the pack registry.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path

from .config import ConfigError
from .sources import Source, frontmatter, load_pack, render_instructions, skills, sources
from .tokens import estimate_tokens

CMD_ENV = "BRAINRC_EVAL_CMD"
TIMEOUT = 600  # seconds per model call


class EvalError(Exception):
    pass


def load_tasks(path: Path) -> list[dict]:
    """The `[[case]]` entries of a tasks file: a `prompt`, optional `skills` (the pack's skills whose
    body joins the context, as if the harness had loaded them) and `[[case.check]]` entries that each
    `matches` or has `absent` a regex in the reply."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise EvalError(f"{path}: {e}") from None
    cases = []
    for i, case in enumerate(data.get("case", []), 1):
        where = f"{path.name} case {i}"
        if not isinstance(case.get("prompt"), str) or not case["prompt"].strip():
            raise EvalError(f"{where}: needs a `prompt`")
        checks = case.get("check", [])
        if not checks:
            raise EvalError(f"{where}: needs at least one [[case.check]]")
        for check in checks:
            if sum(k in check for k in ("matches", "absent")) != 1:
                raise EvalError(f"{where}: each check has one of `matches` or `absent`")
            try:
                re.compile(check.get("matches", check.get("absent", "")))
            except re.error as e:
                raise EvalError(f"{where}: bad regex: {e}") from None
        cases.append(
            {
                "id": case.get("id", str(i)),
                "prompt": case["prompt"],
                "skills": list(case.get("skills", [])),
                "checks": checks,
            }
        )
    if not cases:
        raise EvalError(f"{path}: no [[case]] entries")
    return cases


def context(srcs: list[Source], loaded: list[Path]) -> str:
    """What a session starts with: the rendered rules, the skill index, and any loaded skill bodies."""
    index = [f"- {s.name}: {frontmatter(s / 'SKILL.md').get('description', '')}" for src in srcs for s in skills(src)]
    parts = [render_instructions(srcs).rstrip()]
    if index:
        parts.append("Skills you can load:\n" + "\n".join(index))
    parts += [f"Loaded skill {p.name}:\n{(p / 'SKILL.md').read_text(encoding='utf-8').strip()}" for p in loaded]
    return "\n\n".join(parts)


def build_prompt(ctx: str, request: str) -> str:
    return f"<context>\n{ctx}\n</context>\n\nRequest:\n{request}\n"


def argv(cmd: str) -> list[str]:
    """The command's words. On Windows, backslashes in paths stay and the program is looked up on
    PATH (so `claude` finds `claude.cmd`)."""
    if os.name != "nt":
        return shlex.split(cmd)
    words = [w[1:-1] if len(w) >= 2 and w[0] == w[-1] and w[0] in "\"'" else w for w in shlex.split(cmd, posix=False)]
    if words:
        words[0] = shutil.which(words[0]) or words[0]
    return words


def call(cmd: str, prompt: str) -> dict:
    """One model call, run in a fresh empty folder so the command can't read or write the caller's:
    the reply text and its tokens and cost. A command that prints a JSON object with `result` (and
    `usage`, `total_cost_usd`, as `claude -p --output-format json` does) gives real numbers; any
    other reply is plain text, and its tokens are estimated. A JSON reply with `is_error` true is a
    failed call, not an answer to grade."""
    with tempfile.TemporaryDirectory(prefix="brainrc-eval-", ignore_cleanup_errors=True) as cwd:
        done = subprocess.run(argv(cmd), input=prompt, capture_output=True, text=True, timeout=TIMEOUT, cwd=cwd)
    if done.returncode != 0:
        raise EvalError(f"{cmd}: exit {done.returncode}: {done.stderr.strip()[:500]}")
    try:
        data = json.loads(done.stdout)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict) and data.get("is_error"):
        raise EvalError(f"{cmd}: the model reported an error: {str(data.get('result', ''))[:500]}")
    if isinstance(data, dict) and isinstance(data.get("result"), str):
        usage = data.get("usage") or {}
        tokens_in = sum(
            usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        )
        cost = data.get("total_cost_usd")
        if tokens_in and isinstance(usage.get("output_tokens"), int):
            return {
                "text": data["result"],
                "input_tokens": tokens_in,
                "output_tokens": usage["output_tokens"],
                "cost_usd": cost if isinstance(cost, (int, float)) else None,
                "estimated": False,
            }
        text = data["result"]
    else:
        text = done.stdout
    return {
        "text": text,
        "input_tokens": estimate_tokens(prompt),
        "output_tokens": estimate_tokens(text),
        "cost_usd": None,
        "estimated": True,
    }


def passes(case: dict, reply: str) -> bool:
    return all(
        bool(re.search(c["matches"], reply, re.M)) if "matches" in c else not re.search(c["absent"], reply, re.M)
        for c in case["checks"]
    )


def _side(results: list[dict]) -> dict:
    total, passed = len(results), sum(r["passed"] for r in results)
    costs = [r["cost_usd"] for r in results]
    return {
        "passed": passed,
        "total": total,
        "success_rate": round(passed / total, 4) if total else 0.0,
        "input_tokens": sum(r["input_tokens"] for r in results),
        "output_tokens": sum(r["output_tokens"] for r in results),
        "cost_usd": round(sum(costs), 6) if costs and None not in costs else None,
    }


def _delta(a: dict, b: dict) -> dict:
    out = {
        k: (None if a[k] is None or b[k] is None else round(b[k] - a[k], 6))
        for k in ("success_rate", "input_tokens", "output_tokens", "cost_usd")
    }
    return {k: (round(v, 4) if k == "success_rate" and v is not None else v) for k, v in out.items()}


def run(pack_dir: Path, cmd: str, runs: int = 1, files: list[Path] | None = None) -> dict:
    pack = load_pack(pack_dir.resolve())
    tasks = [Path(f) for f in files or []] or [pack.root / "evals" / "tasks.toml"]
    for path in tasks:
        if not path.is_file():
            raise EvalError(f"no {path}: a pack's task cases live in evals/tasks.toml")
    cases = [c for path in tasks for c in load_tasks(path)]
    # Leave the pack out of the without side by folder and by name, so a copy enabled from another
    # folder (or under another key) doesn't load it twice.
    base = [s for s in sources() if s.root.resolve() != pack.root and pack.name not in (s.name, s.key)]
    own = {s.name: s for s in skills(pack)}
    for case in cases:
        unknown = sorted(set(case["skills"]) - set(own))
        if unknown:
            raise EvalError(f"case {case['id']}: {unknown} not a skill of {pack.name}")
    without, with_ = [], []
    rows, error = [], None
    for case in cases:
        sides = {
            "without": build_prompt(context(base, []), case["prompt"]),
            "with": build_prompt(context(base + [pack], [own[n] for n in case["skills"]]), case["prompt"]),
        }
        for _ in range(runs):
            for side, prompt in sides.items():
                try:
                    got = call(cmd, prompt)
                except (EvalError, OSError, subprocess.TimeoutExpired) as e:
                    error = f"case {case['id']} {side}: {e}"  # stop, but keep what was already paid for
                    break
                result = {**got, "passed": passes(case, got["text"])}
                (without if side == "without" else with_).append(result)
                rows.append((case["id"], side, result["passed"]))
            if error:
                break
        if error:
            break
    paid = [r["cost_usd"] for r in without + with_]
    spent = round(sum(paid), 6) if paid and None not in paid else None
    if len(without) > len(with_):
        without.pop()  # its "with" call failed: shown per case, but an unpaired result would skew the totals
    a, b = _side(without), _side(with_)
    return {
        "pack": pack.name,
        "cases": len(cases),
        "runs": runs,
        "estimated_tokens": any(r["estimated"] for r in without + with_),
        "without": a,
        "with": b,
        "delta": _delta(a, b) if error is None else None,
        "spent_usd": spent,
        "complete": error is None,
        "error": error,
        "_rows": rows,
    }


def cmd_eval(pack: str, cmd: str | None, runs: int, as_json: bool, files: list[str] | None = None) -> int:
    cmd = cmd or os.environ.get(CMD_ENV, "")
    if not cmd.strip():
        print(
            f"ERROR no model command: pass --cmd, or set {CMD_ENV} (for example "
            "'claude -p --output-format json --safe-mode --tools \"\" --no-session-persistence')"
        )
        return 2
    if runs < 1:
        print("ERROR --runs must be 1 or more")
        return 2
    try:
        report = run(Path(pack), cmd, runs, [Path(f) for f in files or []])
    except (EvalError, ConfigError, OSError) as e:
        print(f"ERROR {e}")
        return 1
    rows = report.pop("_rows")
    code = 0 if report["complete"] else 1
    if as_json:
        print(json.dumps(report, indent=2))
        return code
    for case_id, side, ok in rows:
        print(f"{'PASS' if ok else 'FAIL'} case {case_id} {side} {report['pack']}")
    a, b, d = report["without"], report["with"], report["delta"]

    def cost(v):
        return "n/a" if v is None else f"${v:.4f}"

    est = " (estimated)" if report["estimated_tokens"] else ""
    print(f"\n{report['pack']}: {report['cases']} cases x {report['runs']} runs")
    print(
        f"  without: {a['passed']}/{a['total']} passed, {a['input_tokens']} in / {a['output_tokens']} out tokens{est}, cost {cost(a['cost_usd'])}"
    )
    print(
        f"  with:    {b['passed']}/{b['total']} passed, {b['input_tokens']} in / {b['output_tokens']} out tokens{est}, cost {cost(b['cost_usd'])}"
    )
    if d is None:
        print("  delta:   none, the run didn't finish")
    else:
        dcost = "n/a" if d["cost_usd"] is None else f"{d['cost_usd']:+.4f}"
        print(
            f"  delta:   success {d['success_rate']:+.0%}, {d['input_tokens']:+} in / {d['output_tokens']:+} out "
            f"tokens, cost {dcost}"
        )
    print(f"  spent:   {cost(report['spent_usd'])} on every call that finished")
    if report["error"]:
        print(
            f"ERROR {report['error']}\nStopped there: the totals above count only the pairs of calls (with "
            "and without) that both finished."
        )
    return code
