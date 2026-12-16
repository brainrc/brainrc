"""Review habits as `validate` warnings (#426): size caps on rule and skill files, the headings a
domain skill keeps, and agents granted write or shell tools their prompt never uses. The caps and
lists live here, and only here."""
from __future__ import annotations

import re

from .sources import Source, markdown_files, parse_frontmatter, rule_text, skills
from .tokens import estimate_tokens

RULE_WARN_TOKENS = 400      # one rule file; rules load in every session (core's biggest is ~190)
SKILL_WARN_TOKENS = 5000    # one SKILL.md; past this, move detail into references/ (Gatework's ~4,200)

# A domain skill's sections; a heading matches when it starts with a name's first two words
# ("Validate (offline)", "Never without explicit approval").
DOMAIN_HEADINGS = ("Validate", "Conventions", "Review checklist", "Never without approval")

# Tools that write or run things, each with words whose presence in the agent's prompt shows it
# uses the tool. A tool named in the prompt counts too.
WRITE_TOOLS = {
    "Write": ("write", "writes", "create", "creates", "save", "saves"),
    "Edit": ("edit", "edits", "change", "changes", "fix", "fixes", "modify", "modifies", "update", "updates"),
    "MultiEdit": ("edit", "edits", "change", "changes", "fix", "fixes", "modify", "modifies", "update", "updates"),
    "NotebookEdit": ("notebook", "notebooks"),
    "Bash": ("run", "runs", "execute", "executes", "command", "commands", "shell"),
}

HEADING = re.compile(r"^##\s+(.+?)\s*$", re.M)
FENCE = re.compile(r"^(```|~~~).*?^\1", re.S | re.M)


def domain_skills(src: Source) -> set[str]:
    """Skills a pack's [[extensions.gatework.domains]] rows name."""
    ext = src.meta.get("extensions")
    gatework = ext.get("gatework") if isinstance(ext, dict) else None
    rows = gatework.get("domains") if isinstance(gatework, dict) else None  # validate names a bad shape
    if not isinstance(rows, list):
        return set()
    lists = [row.get("skills") for row in rows if isinstance(row, dict)]
    return {s for skills in lists if isinstance(skills, list) for s in skills if isinstance(s, str)}


def _split(text: str) -> tuple[dict[str, str], str]:
    """A file's frontmatter, and the text after it without fenced code."""
    lines = text.splitlines()
    meta, start = parse_frontmatter(lines)
    return meta, FENCE.sub("", "\n".join(lines[start:]))


def missing_headings(text: str) -> list[str]:
    """DOMAIN_HEADINGS the text has no `## ` heading for."""
    found = [h.lower() for h in HEADING.findall(_split(text)[1])]
    return [want for want in DOMAIN_HEADINGS
            if not any(h.startswith(" ".join(want.lower().split()[:2])) for h in found)]


def unused_tools(text: str) -> list[str]:
    """Granted WRITE_TOOLS the agent's prompt never names or describes using."""
    meta, body = _split(text)
    granted = [t.strip() for t in meta.get("tools", "").split(",") if t.strip()]
    words = set(re.findall(r"[a-z]+", body.lower()))
    return [t for t in granted if t in WRITE_TOOLS and not re.search(rf"\b{t}\b", body)
            and not words.intersection(WRITE_TOOLS[t])]


def findings(src: Source) -> list[str]:
    """Warnings for one source."""
    warnings = []
    for f in markdown_files("rules", src):
        n = estimate_tokens(rule_text(f))
        if n > RULE_WARN_TOKENS:
            warnings.append(f"{src.rel(f)}: ~{n} tokens, over the {RULE_WARN_TOKENS} a rule file may hold "
                            "(rules load in every session); move detail into a skill")
    domains = domain_skills(src)
    for s in skills(src):
        text = (s / "SKILL.md").read_text()
        n = estimate_tokens(text)
        if n > SKILL_WARN_TOKENS:
            warnings.append(f"{src.rel(s)}: SKILL.md is ~{n} tokens, over {SKILL_WARN_TOKENS}; "
                            "move detail into references/")
        missing = missing_headings(text) if s.name in domains else []
        if missing:
            warnings.append(f"{src.rel(s)}: domain skill missing "
                            f"{', '.join(f'`## {h}`' for h in missing)} ({' / '.join(DOMAIN_HEADINGS)})")
    for f in markdown_files("agents", src):
        for tool in unused_tools(f.read_text()):
            warnings.append(f"{src.rel(f)}: grants `{tool}`, which its prompt never names or uses; "
                            "drop it from `tools`")
    return warnings

