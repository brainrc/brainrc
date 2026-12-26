"""`brainrc guard stats` (#408): counts of the guards' decisions from guard-log.jsonl.

The hooks append one JSON line per decision to $BRAINRC_HOME/guard-log.jsonl (moved to
guard-log.jsonl.1 past about 1 MB): time, harness, rule id, decision, repository and the words the
rule matched. Nothing here writes; it reads both files and counts.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

from . import config

LOG_FILE = "guard-log.jsonl"
DECISIONS = ("deny", "ask", "allow")


def log_files() -> list[Path]:
    home = config.settings_home()
    return [home / f"{LOG_FILE}.1", home / LOG_FILE]


def entries(days: int | None, now: float | None = None) -> list[dict]:
    """Every readable entry newer than `days` days (all with None), oldest first."""
    cutoff = (
        None if days is None else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime((now or time.time()) - days * 86400))
    )
    found = []
    for path in log_files():
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if (
                isinstance(entry, dict)
                and isinstance(entry.get("time"), str)
                and entry.get("decision") in DECISIONS
                and (cutoff is None or entry["time"] >= cutoff)
            ):
                found.append(entry)
    return found


def summary(found: list[dict]) -> dict:
    """{"total", "decisions": {decision: n}, "rules": [{rule, decision, count, harnesses}], "harnesses"}."""
    by_rule: dict[tuple[str, str], Counter] = {}
    for e in found:
        by_rule.setdefault((str(e.get("rule")), e["decision"]), Counter())[str(e.get("harness"))] += 1
    rules = [
        {"rule": rule, "decision": decision, "count": sum(c.values()), "harnesses": dict(c.most_common())}
        for (rule, decision), c in by_rule.items()
    ]
    rules.sort(key=lambda r: (DECISIONS.index(r["decision"]), -r["count"], r["rule"]))
    return {
        "total": len(found),
        "decisions": {d: sum(1 for e in found if e["decision"] == d) for d in DECISIONS},
        "rules": rules,
        "harnesses": dict(Counter(str(e.get("harness")) for e in found).most_common()),
    }


def cmd_stats(days: int, as_json: bool = False) -> int:
    if days < 1:
        print("ERROR --days must be 1 or more")
        return 2
    report = summary(entries(days))
    if as_json:
        print(json.dumps({"days": days, **report}, indent=2))
        return 0
    where = config.tilde(log_files()[1])
    if not report["total"]:
        print(f"No guard decisions in the last {days} day(s) ({where}).")
        return 0
    counts = ", ".join(f"{report['decisions'][d]} {d}" for d in DECISIONS)
    print(f"Guard decisions, last {days} day(s): {counts} ({where})\n")
    width = max(len(r["rule"]) for r in report["rules"])
    for r in report["rules"]:
        tools = ", ".join(f"{h} {n}" for h, n in r["harnesses"].items())
        print(f"  {r['decision'].upper():6} {r['rule']:{width}}  {r['count']:>5}  {tools}")
    return 0
