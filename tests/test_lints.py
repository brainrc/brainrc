"""`validate` lints (#426): each fires on a fixture that breaks it and stays quiet on the example
pack and on core."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from brainrc import lints, tokens  # noqa: E402
from brainrc.sources import Source, load_pack  # noqa: E402

DOMAIN = """---
name: acme-web
description: Acme web conventions. Use when a change touches web/.
---

## Validate (offline)
`make lint`

## Conventions
Short.

## Review checklist
- One.

## Never without explicit approval
- Deploy.
"""

AGENT = """---
name: acme-checker
description: Checks things. Use after a change.
tools: {tools}
model: inherit
---

## Method
Read the diff and report what you find.
"""


class LintTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        for folder in ("rules", "skills/acme-web", "agents"):
            (self.root / folder).mkdir(parents=True)
        (self.root / "rules/50-acme.md").write_text("---\ntrigger: always_on\n---\n\n- Be brief.\n")
        (self.root / "skills/acme-web/SKILL.md").write_text(DOMAIN)
        (self.root / "agents/acme-checker.md").write_text(AGENT.format(tools="Read, Grep, Glob"))
        meta = {"extensions": {"gatework": {"domains": [{"files": "`web/*`", "skills": ["acme-web"]}]}}}
        self.src = Source("acme", self.root, "acme-", meta)

    def test_quiet_on_a_clean_pack(self):
        self.assertEqual(lints.findings(self.src), [])

    def test_rule_over_its_cap(self):
        (self.root / "rules/50-acme.md").write_text(
            "---\ntrigger: always_on\n---\n\n" + "word " * lints.RULE_WARN_TOKENS
        )
        [warning] = lints.findings(self.src)
        self.assertIn("acme:rules/50-acme.md: ~", warning)
        self.assertIn(f"over the {lints.RULE_WARN_TOKENS}", warning)

    def test_skill_over_its_cap(self):
        (self.root / "skills/acme-web/SKILL.md").write_text(DOMAIN + "x" * 4 * lints.SKILL_WARN_TOKENS)
        [warning] = lints.findings(self.src)
        self.assertIn("acme:skills/acme-web: SKILL.md is ~", warning)

    def test_domain_skill_missing_headings(self):
        text = DOMAIN.replace("## Conventions", "## Style").replace("## Never without explicit approval", "## Don't")
        (self.root / "skills/acme-web/SKILL.md").write_text(text)
        [warning] = lints.findings(self.src)
        self.assertIn(
            "acme:skills/acme-web: domain skill missing `## Conventions`, `## Never without approval`", warning
        )

    def test_headings_in_code_blocks_dont_count(self):
        text = DOMAIN.replace("## Conventions\nShort.", "```\n## Conventions\n```")
        self.assertEqual(lints.missing_headings(text), ["Conventions"])

    def test_a_skill_no_domain_row_names_has_no_heading_rule(self):
        (self.root / "skills/acme-web/SKILL.md").write_text(DOMAIN.replace("## Validate", "## Steps"))
        self.src.meta = {}
        self.assertEqual(lints.findings(self.src), [])

    def test_a_malformed_extensions_table_is_left_to_validate(self):
        for meta in (
            {"extensions": "x"},
            {"extensions": {"gatework": []}},
            {"extensions": {"gatework": {"domains": 1}}},
        ):
            with self.subTest(meta=meta):
                self.src.meta = meta
                self.assertEqual(lints.findings(self.src), [])

    def test_a_domains_row_whose_skills_is_not_a_list_names_no_skill(self):
        # #462: an int or bool crashed the lint step; a string was read letter by letter
        (self.root / "skills/acme-web/SKILL.md").write_text(DOMAIN.replace("## Validate", "## Steps"))
        for skills in (5, True, "acme-web", [5, None]):
            with self.subTest(skills=skills):
                self.src.meta = {"extensions": {"gatework": {"domains": [{"files": "`web/*`", "skills": skills}]}}}
                self.assertEqual(lints.domain_skills(self.src), set())
                self.assertEqual(lints.findings(self.src), [])

    def test_agent_granted_tools_it_never_uses(self):
        (self.root / "agents/acme-checker.md").write_text(AGENT.format(tools="Read, Grep, Write, Bash"))
        self.assertEqual(
            lints.findings(self.src),
            [
                "acme:agents/acme-checker.md: grants `Write`, which its prompt never names or uses; drop it from `tools`",
                "acme:agents/acme-checker.md: grants `Bash`, which its prompt never names or uses; drop it from `tools`",
            ],
        )

    def test_agent_that_uses_its_tools(self):
        text = AGENT.format(tools="Read, Edit, Bash").replace("Read the diff", "Run the tests, fix")
        (self.root / "agents/acme-checker.md").write_text(text)
        self.assertEqual(lints.findings(self.src), [])
        named = AGENT.format(tools="Read, Write").replace("report", "use Write for")
        self.assertEqual(lints.unused_tools(named), [])

    def test_list_forms_and_patterns_are_read_as_tools(self):
        # #463: `[Read, Write, Bash]` read the last as `Bash]`; a pattern like Bash(git:*) was skipped
        block = AGENT.replace("tools: {tools}", "tools:\n  - Read\n  - Write")
        for text in (AGENT.format(tools="[Read, Write, Bash]"), AGENT.format(tools="Read, Bash(git:*)"), block):
            with self.subTest(text=text.splitlines()[3]):
                self.assertTrue(lints.unused_tools(text))
        self.assertEqual(lints.unused_tools(AGENT.format(tools="[Read, Write, Bash]")), ["Write", "Bash"])
        self.assertEqual(lints.granted_tools({"tools": "Read, Bash(git:*)"}), ["Read", "Bash"])

    def test_an_agent_with_no_tools_key_gets_every_tool(self):
        (self.root / "agents/acme-checker.md").write_text(AGENT.replace("tools: {tools}\n", ""))
        self.assertEqual(
            lints.findings(self.src),
            ["acme:agents/acme-checker.md: has no `tools`, so it gets every tool; list the ones it needs"],
        )

    def test_a_noun_or_a_ban_is_not_a_use(self):
        # #463: "Review the changes" isn't editing, and "Never use Bash" isn't running anything
        for line in (
            "Review the changes.",
            "Read the last CI run.",
            "Post a status update.",
            "Never write, edit or run commands.",
            "Never use Bash.",
            "Don't edit files.",
        ):
            with self.subTest(line=line):
                text = AGENT.format(tools="Read, Edit, Bash").replace("Read the diff and report what you find.", line)
                self.assertEqual(lints.unused_tools(text), ["Edit", "Bash"])
        new_agent = (ROOT / "brainrc/_templates/items/agent.md").read_text()
        method = new_agent[new_agent.index("1. Replace") : new_agent.index("## Must not")]
        text = "---\nname: acme-x\ndescription: x\ntools: Read, Edit, MultiEdit\n---\n" + new_agent.replace(
            method, "1. Read the diff.\n\n"
        )
        self.assertEqual(lints.unused_tools(text), ["Edit", "MultiEdit"])  # its Must not line is a ban

    def test_a_ban_anywhere_in_a_sentence_bans_the_rest(self):
        # review of #493: a ban after the sentence's first word, or behind markup, still bans
        for line in (
            "You must never edit files or run commands.",
            "You never fix or run anything.",
            "**Never** edit files or use Bash.",
            "> Never edit files or use Bash.",
            "> - _Don't_ edit files; never use Bash.",
            "Read the diff, and do not run or edit anything.",
            "Read the diff.\n\n## Must not\n\n### Files\nEdit files or use Bash.",
        ):
            with self.subTest(line=line):
                text = AGENT.format(tools="Read, Edit, Bash").replace("Read the diff and report what you find.", line)
                self.assertEqual(lints.unused_tools(text), ["Edit", "Bash"])
        text = AGENT.format(tools="Read, Edit, Bash").replace(
            "Read the diff and report what you find.", "Run the tests, then fix what fails; never push."
        )
        self.assertEqual(lints.unused_tools(text), [])

    def test_a_ban_ends_at_its_clause_and_a_condition_bans_nothing(self):
        # second review of #493: a use after ", and", ", but", a dash or until isn't banned, nor one
        # after a "never" inside an if or when clause; a bare comma in a verb list keeps the ban
        for tools, line in (
            ("Read, Bash", "Never push to main, and run the tests before each commit."),
            ("Read, Bash", "Don't push to main, run the tests instead."),
            ("Read, Bash", "Never push to main - run the tests first."),
            ("Read, Edit", "Do not touch tests, but fix the code."),
            ("Read, Edit", "Don't stop until you fix every failure."),
            ("Read, Edit", "If the tests never pass, fix them."),
            ("Read, Bash", "When CI never finishes, run it again."),
            ("Read, Bash", "Never push to main and always run the tests."),
        ):
            with self.subTest(line=line):
                text = AGENT.format(tools=tools).replace("Read the diff and report what you find.", line)
                self.assertEqual(lints.unused_tools(text), [])
        text = AGENT.format(tools="Read, Write, Edit, Bash").replace(
            "Read the diff and report what you find.", "Never write, edit or run commands."
        )
        self.assertEqual(lints.unused_tools(text), ["Write", "Edit", "Bash"])

    def test_only_a_shell_code_block_counts(self):
        # review of #493: "run 42 failed" in a text block runs nothing, update(cfg) in Python edits nothing
        for block in ("```text\nrun 42 failed\n```", "```python\nupdate(cfg)\n```", "```\nrun the tests\n```"):
            with self.subTest(block=block):
                text = AGENT.format(tools="Read, Edit, Bash").replace("report what you find.", "report.\n\n" + block)
                self.assertEqual(lints.unused_tools(text), ["Edit", "Bash"])
        for shell in ("console", "shell-session", "shellscript"):
            block = f"report.\n\n```{shell}\n$ make\n```"
            text = AGENT.format(tools="Read, Bash").replace("report what you find.", block)
            self.assertEqual(lints.unused_tools(text), [], shell)

    def test_a_contraction_before_a_verb_acts(self):
        # review of #493: "you'll" split into "you" and "ll", so "you'll run" didn't count
        for line in ("We'll run the tests.", "You\u2019ll run the tests.", "Then we run the tests."):
            with self.subTest(line=line):
                text = AGENT.format(tools="Read, Bash").replace("Read the diff and report what you find.", line)
                self.assertEqual(lints.unused_tools(text), [])

    def test_a_verb_that_acts_or_a_command_in_a_code_block_is_a_use(self):
        for tools, line in (
            ("Read, Edit, Bash", "Run the tests, then fix what fails."),
            ("Read, Edit", "Read the diff and update the docs."),
            ("Read, Bash", "Read the diff.\n\n```bash\nmake test\n```"),
            ("Read, Bash", "Read the diff.\n\n## Must not\nEdit files. Bash is for tests only."),
            ("Read, Write", "Read the diff.\n\n## Writes\n`report.md`"),
        ):
            with self.subTest(line=line):
                text = AGENT.format(tools=tools).replace("Read the diff and report what you find.", line)
                self.assertEqual(lints.unused_tools(text), [])

    def test_deeper_headings_count_and_a_heading_needs_every_word(self):
        self.assertEqual(lints.missing_headings(DOMAIN.replace("## Validate", "### Validate")), [])
        text = DOMAIN.replace("## Never without explicit approval", "## Never without exception")
        self.assertEqual(lints.missing_headings(text), ["Never without approval"])

    def test_example_packs_and_core_are_quiet(self):
        for pack in ("pack-acme", "pack-homelab", "pack-template"):
            src = load_pack(ROOT / "examples" / pack)
            self.assertEqual(lints.findings(src), [], pack)
        core = Source("core", ROOT)
        self.assertEqual(lints.findings(core), [])
        self.assertLessEqual(tokens.always_tokens(core)[0], tokens.CORE_ALWAYS_BUDGET)


if __name__ == "__main__":
    unittest.main()
