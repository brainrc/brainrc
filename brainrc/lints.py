"""Review habits as `validate` warnings (#426): size caps on rule and skill files, the headings a
domain skill keeps, and agents granted write or shell tools their prompt never uses. The caps and
lists live here, and only here."""

from __future__ import annotations

import re

from .sources import Source, markdown_files, parse_frontmatter, rule_text, skills
from .tokens import estimate_tokens

RULE_WARN_TOKENS = 400  # one rule file; rules load in every session (core's biggest is ~190)
SKILL_WARN_TOKENS = 5000  # one SKILL.md; past this, move detail into references/ (Gatework's ~4,200)

# A domain skill's sections; a heading matches when it starts with a name's first two words
# ("Validate (offline)", "Never without explicit approval").
DOMAIN_HEADINGS = ("Validate", "Conventions", "Review checklist", "Never without approval")

# Tools that write or run things, each with verbs whose use in the agent's prompt shows it uses
# the tool. A tool named in the prompt counts too. A verb counts only where it acts: first in a line,
# list item or sentence, or after a word like and, then or to ("Review the changes", "the last CI
# run" and "a status update" use none). Text under a Must not heading (its subheadings too), and the
# rest of a sentence from never, don't or must not on, is a ban, not a use.
WRITE_TOOLS = {
    "Write": ("write", "writes", "create", "creates", "save", "saves"),
    "Edit": ("edit", "edits", "change", "changes", "fix", "fixes", "modify", "modifies", "update", "updates"),
    "MultiEdit": ("edit", "edits", "change", "changes", "fix", "fixes", "modify", "modifies", "update", "updates"),
    "NotebookEdit": ("notebook", "notebooks"),
    "Bash": ("run", "runs", "execute", "executes", "command", "commands", "shell"),
}
NOUNS_TOO = {
    "change",
    "changes",
    "update",
    "updates",
    "run",
    "runs",
    "command",
    "commands",
    "edit",
    "edits",
    "fix",
    "fixes",
    "save",
    "saves",
    "shell",
    "notebook",
    "notebooks",
}
ACT_AFTER = {
    "and",
    "or",
    "then",
    "to",
    "also",
    "it",
    "you",
    "we",
    "i",
    "they",
    "must",
    "may",
    "can",
    "should",
    "will",
    "please",
    "you'll",
    "we'll",
    "i'll",
    "they'll",
    "let's",
}
BAN_HEADING = re.compile(r"^(must not|never|don.t|do not)\b", re.I)
# Where a ban starts in a sentence; the rest of the sentence is banned ("You must never edit files").
BAN = re.compile(r"\b(never|don'?t|do not|must not|mustn'?t)\b", re.I)
# Where a ban ends: a comma before and, but, then, so or instead, or before the clause that says
# instead; a dash between spaces; but, until, unless, before or always. A bare comma doesn't end
# one, so "Never write, edit or run commands" bans all three.
BAN_END = re.compile(
    r",\s*(?:and|but|then|so|instead)\b|,(?=[^,]*\binstead\b)|\s+[\u2013\u2014-]{1,2}\s+"
    r"|\b(?:but|until|unless|before|always)\b",
    re.I,
)
# A clause that opens with one of these is a condition: "If the tests never pass, fix them" bans nothing.
CONDITION = re.compile(r"(if|when|while|once|until|unless)\b", re.I)

HEADING = re.compile(r"^#{2,6}\s+(.+?)\s*$", re.M)
LEVEL_HEADING = re.compile(r"^(#{2,6})\s+(.+?)\s*$")
SHELLS = ("bash", "sh", "shell", "console", "zsh", "shell-session", "sh-session", "shellsession", "shellscript")
SHELL_BLOCK = re.compile(rf"^(```|~~~)[ \t]*({'|'.join(SHELLS)})(?![\w-])", re.M)
FENCE = re.compile(r"^(```|~~~)[ \t]*([\w+-]*).*?^\1", re.S | re.M)


def domain_skills(src: Source) -> set[str]:
    """Skills a pack's [[extensions.gatework.domains]] rows name."""
    ext = src.meta.get("extensions")
    gatework = ext.get("gatework") if isinstance(ext, dict) else None
    rows = gatework.get("domains") if isinstance(gatework, dict) else None  # validate names a bad shape
    if not isinstance(rows, list):
        return set()
    lists = [row.get("skills") for row in rows if isinstance(row, dict)]
    return {s for skills in lists if isinstance(skills, list) for s in skills if isinstance(s, str)}


def _split(text: str, keep_shell: bool = False) -> tuple[dict[str, str], str]:
    """A file's frontmatter, and the text after it, without fenced code; keep_shell keeps shell
    blocks (an agent's commands are often in one; "run 42 failed" in a text block runs nothing)."""
    lines = text.splitlines()
    meta, start = parse_frontmatter(lines)
    body = "\n".join(lines[start:])
    return meta, FENCE.sub(lambda m: m[0] if keep_shell and m[2].lower() in SHELLS else "", body)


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


def _sentences(body: str):
    """(heading, None) for each heading and (None, sentence) for each sentence outside a ban, each
    sentence cut where a ban starts. Under a Must not heading and its subheadings a sentence that
    starts with a verb is a ban ("Edit files" there bans Edit; "Bash is for tests" doesn't)."""
    ban_level = None
    for line in body.splitlines():
        if m := LEVEL_HEADING.match(line):
            if ban_level is None or len(m[1]) <= ban_level:
                ban_level = len(m[1]) if BAN_HEADING.match(m[2]) else None
                yield m[2], None
            continue
        line = re.sub(r"^\s*(?:>\s*)*(?:(?:[-*+]|\d+[.)])\s+)?", "", line.replace("\u2019", "'"))
        for sentence in re.split(r"(?<=[.!?;:])\s+", line):
            sentence = sentence.lstrip("*_> \t")
            first = re.match(r"\s*(\w+)\s*(\w*)", sentence)
            if ban_level is not None and first and first[2] not in ("is", "are", "may", "can"):
                continue
            for part in _unbanned_parts(sentence):
                if part.strip():
                    yield None, part


def _unbanned_parts(sentence: str) -> list[str]:
    """The parts of a sentence outside its bans: each ban runs from never, don't or must not to the
    sentence's end or a BAN_END, and doesn't start inside a CONDITION clause."""
    parts, pos = [], 0
    while True:
        ban, at = None, pos
        while m := BAN.search(sentence, at):
            if not CONDITION.match(sentence[pos : m.start()].split(",")[-1].strip()):
                ban = m
                break
            at = m.end()
        if ban is None:
            return parts + [sentence[pos:]]
        parts.append(sentence[pos : ban.start()])
        end = BAN_END.search(sentence, ban.end())
        if end is None:
            return parts
        pos = end.end()


def _acting_words(body: str) -> set[str]:
    """The words the prompt acts with, bans left out (see WRITE_TOOLS)."""
    words = set()
    for heading, sentence in _sentences(body):
        if heading:
            if re.match(r"(writes|edits)\b", heading, re.I):
                words |= {"write", "edit"}  # a Writes section lists the files it writes or edits
            continue
        tokens = re.findall(r"[a-z]+(?:'[a-z]+)?|,", sentence.lower())  # pyright: ignore[reportOptionalMemberAccess] - typed in #486
        for i, tok in enumerate(tokens):
            if tok not in NOUNS_TOO or i == 0 or tokens[i - 1] in ACT_AFTER or tokens[i - 1] == ",":
                words.add(tok)
    return words


def _named(tool: str, body: str) -> bool:
    """The prompt names the tool outside a ban."""
    return any(sentence and re.search(rf"\b{tool}\b", sentence) for _, sentence in _sentences(body))


def unused_tools(text: str) -> list[str]:
    """Granted WRITE_TOOLS the agent's prompt never names or acts with."""
    meta, body = _split(text, keep_shell=True)
    words = _acting_words(meta.get("description", "") + "\n\n" + body)
    if SHELL_BLOCK.search(body):
        words.add("shell")  # a shell code block is commands it runs
    return [
        t
        for t in granted_tools(meta) or []
        if t in WRITE_TOOLS and not _named(t, body) and not words.intersection(WRITE_TOOLS[t])
    ]


def findings(src: Source) -> list[str]:
    """Warnings for one source."""
    warnings = []
    for f in markdown_files("rules", src):
        n = estimate_tokens(rule_text(f))
        if n > RULE_WARN_TOKENS:
            warnings.append(
                f"{src.rel(f)}: ~{n} tokens, over the {RULE_WARN_TOKENS} a rule file may hold "
                "(rules load in every session); move detail into a skill"
            )
    domains = domain_skills(src)
    for s in skills(src):
        text = (s / "SKILL.md").read_text(encoding="utf-8")
        n = estimate_tokens(text)
        if n > SKILL_WARN_TOKENS:
            warnings.append(
                f"{src.rel(s)}: SKILL.md is ~{n} tokens, over {SKILL_WARN_TOKENS}; move detail into references/"
            )
        missing = missing_headings(text) if s.name in domains else []
        if missing:
            warnings.append(
                f"{src.rel(s)}: domain skill missing "
                f"{', '.join(f'`## {h}`' for h in missing)} ({' / '.join(DOMAIN_HEADINGS)})"
            )
    for f in markdown_files("agents", src):
        text = f.read_text(encoding="utf-8")
        if granted_tools(_split(text)[0]) is None:
            warnings.append(f"{src.rel(f)}: has no `tools`, so it gets every tool; list the ones it needs")
        for tool in unused_tools(text):
            warnings.append(
                f"{src.rel(f)}: grants `{tool}`, which its prompt never names or uses; drop it from `tools`"
            )
    return warnings
