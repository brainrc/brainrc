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
        (self.root / "rules/50-acme.md").write_text("---\ntrigger: always_on\n---\n\n"
                                                    + "word " * lints.RULE_WARN_TOKENS)
        [warning] = lints.findings(self.src)
        self.assertIn("acme:rules/50-acme.md: ~", warning)
        self.assertIn(f"over the {lints.RULE_WARN_TOKENS}", warning)

    def test_skill_over_its_cap(self):
        (self.root / "skills/acme-web/SKILL.md").write_text(DOMAIN + "x" * 4 * lints.SKILL_WARN_TOKENS)
        [warning] = lints.findings(self.src)
        self.assertIn("acme:skills/acme-web: SKILL.md is ~", warning)

    def test_domain_skill_missing_headings(self):
        text = DOMAIN.replace("## Conventions", "## Style").replace("## Never without explicit approval",
                                                                    "## Don't")
        (self.root / "skills/acme-web/SKILL.md").write_text(text)
        [warning] = lints.findings(self.src)
        self.assertIn("acme:skills/acme-web: domain skill missing `## Conventions`, "
                      "`## Never without approval`", warning)

    def test_headings_in_code_blocks_dont_count(self):
        text = DOMAIN.replace("## Conventions\nShort.", "```\n## Conventions\n```")
        self.assertEqual(lints.missing_headings(text), ["Conventions"])

    def test_a_skill_no_domain_row_names_has_no_heading_rule(self):
        (self.root / "skills/acme-web/SKILL.md").write_text(DOMAIN.replace("## Validate", "## Steps"))
        self.src.meta = {}
        self.assertEqual(lints.findings(self.src), [])

    def test_a_malformed_extensions_table_is_left_to_validate(self):
        for meta in ({"extensions": "x"}, {"extensions": {"gatework": []}}, {"extensions": {"gatework": {"domains": 1}}}):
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
        self.assertEqual(lints.findings(self.src), [
            "acme:agents/acme-checker.md: grants `Write`, which its prompt never names or uses; drop it from `tools`",
            "acme:agents/acme-checker.md: grants `Bash`, which its prompt never names or uses; drop it from `tools`",
        ])

    def test_agent_that_uses_its_tools(self):
        text = AGENT.format(tools="Read, Edit, Bash").replace("Read the diff", "Run the tests, fix")
        (self.root / "agents/acme-checker.md").write_text(text)
        self.assertEqual(lints.findings(self.src), [])
        named = AGENT.format(tools="Read, Write").replace("report", "use Write for")
        self.assertEqual(lints.unused_tools(named), [])

    def test_example_packs_and_core_are_quiet(self):
        for pack in ("pack-acme", "pack-homelab", "pack-template"):
            src = load_pack(ROOT / "examples" / pack)
            self.assertEqual(lints.findings(src), [], pack)
        core = Source("core", ROOT)
        self.assertEqual(lints.findings(core), [])
        self.assertLessEqual(tokens.always_tokens(core)[0], tokens.CORE_ALWAYS_BUDGET)


if __name__ == "__main__":
    unittest.main()
