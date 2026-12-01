"""Facts and their freshness (#153): the dated references of a pack's facts skill.

A facts reference is a Markdown file under a skill's `references/` whose frontmatter has
`verified: YYYY-MM-DD` (the day someone last checked it against its source) and, usually,
`owner:` (who checks it next). `validate` warns, and never fails, once one is older than the
pack's `max_fact_age_days` (DEFAULT_MAX_AGE_DAYS without it). docs/packs.md#facts.
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from pathlib import Path

from .sources import Source, _markdown_under, frontmatter, skills

DEFAULT_MAX_AGE_DAYS = 90
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def today() -> datetime.date:
    """Today's date in UTC: the clock every freshness check reads (tests patch it)."""
    return datetime.datetime.now(datetime.timezone.utc).date()


@dataclass
class Fact:
    path: Path
    verified: datetime.date | None  # None when `verified` isn't a date
    raw: str                        # `verified` as written
    owner: str


def facts(src: Source) -> list[Fact]:
    """Every facts reference in the source's skills, in path order."""
    found = []
    for skill in skills(src):
        refs = skill / "references"
        for path in _markdown_under(refs) if refs.is_dir() else []:
            meta = frontmatter(path)
            if "verified" not in meta:
                continue
            raw = meta["verified"].strip().strip("'\"")
            try:
                day = datetime.date.fromisoformat(raw) if DATE.match(raw) else None
            except ValueError:
                day = None
            found.append(Fact(path, day, raw, meta.get("owner", "").strip().strip("'\"")))
    return found


def max_age(src: Source) -> int:
    """The pack's `max_fact_age_days`, or the default (also when it isn't a whole number, which the
    pack.toml schema reports)."""
    value = src.meta.get("max_fact_age_days", DEFAULT_MAX_AGE_DAYS)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else DEFAULT_MAX_AGE_DAYS


def findings(src: Source, now: datetime.date | None = None) -> tuple[list[str], list[str]]:
    """(errors, warnings) for the source's facts: a `verified` that isn't a date fails; one older
    than max_age(src) days, or in the future, only warns."""
    now = now or today()
    limit = max_age(src)
    errors, warnings = [], []
    for f in facts(src):
        rel = src.rel(f.path)
        if f.verified is None:
            errors.append(f"{rel}: `verified` must be a date, YYYY-MM-DD (got `{f.raw}`)")
            continue
        age = (now - f.verified).days
        if age > limit:
            who = f"with its owner, {f.owner}, " if f.owner else ""
            warnings.append(f"{rel}: fact verified {f.verified.isoformat()}, {age} days ago, past the "
                            f"{limit}-day limit (max_fact_age_days); check it {who}against its source "
                            "and update `verified`")
        elif age < -1:  # a day's grace for time zones ahead of UTC
            warnings.append(f"{rel}: `verified` {f.verified.isoformat()} is in the future")
    return errors, warnings
