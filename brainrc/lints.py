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

# Tools that write or run things, each with verbs whose use in the agent's prompt shows it uses
# the tool. A tool named in the prompt counts too. A verb counts only where it acts: first in a line,
# list item or sentence, or after a word like and, then or to ("Review the changes", "the last CI
# run" and "a status update" use none). Text under a Must not heading, and a sentence that starts
# with never or don't, is a ban, not a use.
WRITE_TOOLS = {
    "Write": ("write", "writes", "create", "creates", "save", "saves"),
    "Edit": ("edit", "edits", "change", "changes", "fix", "fixes", "modify", "modifies", "update", "updates"),
    "MultiEdit": ("edit", "edits", "change", "changes", "fix", "fixes", "modify", "modifies", "update", "updates"),
    "NotebookEdit": ("notebook", "notebooks"),
    "Bash": ("run", "runs", "execute", "executes", "command", "commands", "shell"),
}
NOUNS_TOO = {"change", "changes", "update", "updates", "run", "runs", "command", "commands", "edit", "edits",
             "fix", "fixes", "save", "saves", "shell", "notebook", "notebooks"}
ACT_AFTER = {"and", "or", "then", "to", "also", "it", "you", "must", "may", "can", "should", "will", "please"}
BAN_HEADING = re.compile(r"^(must not|never|don.t|do not)\b", re.I)
BAN_SENTENCE = re.compile(r"^(never|don.t|do not)\b", re.I)

HEADING = re.compile(r"^#{2,6}\s+(.+?)\s*$", re.M)
SHELL_BLOCK = re.compile(r"^(```|~~~)\s*(bash|sh|shell|console|zsh)\b", re.M)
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


def _split(text: str, keep_code: bool = False) -> tuple[dict[str, str], str]:
    """A file's frontmatter, and the text after it, without fenced code unless keep_code (an
    agent's commands are often in a code block)."""
    lines = text.splitlines()
    meta, start = parse_frontmatter(lines)
    body = "\n".join(lines[start:])
    return meta, body if keep_code else FENCE.sub("", body)


def _has_words(heading: str, want: str) -> bool:
    """A heading that starts with the name's first word and holds the rest in order
    ("Never without explicit approval" for "Never without approval")."""
    words, need = re.findall(r"[a-z]+", heading.lower()), want.lower().split()
    if words[:1] != need[:1]:
        return False
    it = iter(words)
    return all(w in it for w in need)


def missing_headings(text: str) -> list[str]:
    """DOMAIN_HEADINGS the text has no heading (`##` or deeper) for."""
    found = HEADING.findall(_split(text)[1])
    return [want for want in DOMAIN_HEADINGS if not any(_has_words(h, want) for h in found)]


def granted_tools(meta: dict[str, str]) -> list[str] | None:
    """An agent's `tools`, as names: a list (`[Read, Bash]` or a block list) or comma-separated, a
    pattern like `Bash(git:*)` read as its tool. None when there is no `tools` key."""
    if "tools" not in meta:
        return None
    value = meta["tools"].strip().removeprefix("[").removesuffix("]")
    return [re.sub(r"\(.*", "", t).strip().strip("'\"") for t in value.split(",") if t.strip()]


def _acting_words(body: str) -> set[str]:
    """The words the prompt acts with, bans left out (see WRITE_TOOLS)."""
    words, banned = set(), False
    for line in body.splitlines():
        if m := HEADING.match(line):
            banned = bool(BAN_HEADING.match(m[1]))
            if re.match(r"(writes|edits)\b", m[1], re.I):
                words |= {"write", "edit"}  # a Writes section lists the files it writes or edits
            continue
        if banned:
            continue
        for sentence in re.split(r"(?<=[.!?;:])\s+", re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line)):
            if BAN_SENTENCE.match(sentence.strip()):
                continue
            tokens = re.findall(r"[a-z]+|,", sentence.lower())
            for i, tok in enumerate(tokens):
                if tok not in NOUNS_TOO or i == 0 or tokens[i - 1] in ACT_AFTER or tokens[i - 1] == ",":
                    words.add(tok)
    return words


def _named(tool: str, body: str) -> bool:
    """The prompt names the tool outside a ban."""
    return any(re.search(rf"\b{tool}\b", line) for line in _unbanned_lines(body))


def _unbanned_lines(body: str) -> list[str]:
    """The prompt's sentences, less bans: one that starts with never or don't, and under a Must not
    heading one that starts with a verb ("Edit files" there bans Edit; "Bash is for tests" doesn't)."""
    lines, banned = [], False
    for line in body.splitlines():
        if m := HEADING.match(line):
            banned = bool(BAN_HEADING.match(m[1]))
            continue
        for sentence in re.split(r"(?<=[.!?;:])\s+", re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line)):
            first = re.match(r"\s*(\w+)\s*(\w*)", sentence)
            if BAN_SENTENCE.match(sentence.strip()) or banned and first and first[2] not in ("is", "are", "may", "can"):
                continue
            lines.append(sentence)
    return lines


def unused_tools(text: str) -> list[str]:
    """Granted WRITE_TOOLS the agent's prompt never names or acts with."""
    meta, body = _split(text, keep_code=True)
    words = _acting_words(meta.get("description", "") + "\n\n" + body)
    if SHELL_BLOCK.search(body):
        words.add("shell")  # a shell code block is commands it runs
    return [t for t in granted_tools(meta) or [] if t in WRITE_TOOLS and not _named(t, body)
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
        text = f.read_text()
        if granted_tools(_split(text)[0]) is None:
            warnings.append(f"{src.rel(f)}: has no `tools`, so it gets every tool; list the ones it needs")
        for tool in unused_tools(text):
            warnings.append(f"{src.rel(f)}: grants `{tool}`, which its prompt never names or uses; "
                            "drop it from `tools`")
    return warnings

