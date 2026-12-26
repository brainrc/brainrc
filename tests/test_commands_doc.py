"""docs/commands.md lists every visible command and each of its options, as the parser defines them."""

import argparse
import re
import unittest
from pathlib import Path

from brainrc import cli

REPO = Path(__file__).resolve().parent.parent
PAGE = REPO / "docs/commands.md"


def visible_commands() -> dict[str, argparse.ArgumentParser]:
    """Each visible command by name; a command with kinds of its own (`new pack`) as one per kind."""
    parser = cli._parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    shown = {a.dest for a in sub._choices_actions if a.help != argparse.SUPPRESS}
    found = {}
    for name, p in sub.choices.items():
        kinds = next((a for a in p._actions if isinstance(a, argparse._SubParsersAction)), None)
        if name in shown:
            found.update({f"{name} {kind}": kp for kind, kp in kinds.choices.items()} if kinds else {name: p})
    return found


def section(text: str, name: str) -> str | None:
    m = re.search(rf"(?ms)^## brainrc {re.escape(name)}\n(.*?)(?=^## |\Z)", text)
    return m.group(1) if m else None


class CommandsDocTest(unittest.TestCase):
    text = PAGE.read_text(encoding="utf-8")

    def test_every_command_has_a_section_with_its_options(self):
        for name, parser in visible_commands().items():
            with self.subTest(command=name):
                body = section(self.text, name)
                self.assertIsNotNone(body, f"docs/commands.md has no `## brainrc {name}` section")
                for action in parser._actions:
                    if isinstance(action, argparse._HelpAction):
                        continue
                    if action.option_strings:
                        for opt in action.option_strings:
                            self.assertRegex(body, rf"`{re.escape(opt)}(?![\w-])", f"{name}: {opt} is not documented")  # pyright: ignore[reportArgumentType] - test code: a wrong type fails the test
                    else:
                        self.assertIn(
                            f"`{action.metavar or action.dest}",
                            body,  # pyright: ignore[reportArgumentType] - test code: a wrong type fails the test
                            f"{name}: argument {action.metavar or action.dest} is not documented",
                        )

    def test_no_section_for_a_command_that_does_not_exist(self):
        documented = set(re.findall(r"(?m)^## brainrc ([a-z -]+)$", self.text))
        self.assertEqual(documented - set(visible_commands()), set())

    def test_top_level_options(self):
        for action in cli._parser()._actions:
            if action.option_strings and not isinstance(action, (argparse._HelpAction, argparse._SubParsersAction)):
                for opt in action.option_strings:
                    self.assertRegex(self.text, rf"`brainrc {re.escape(opt)}(?![\w-])", opt)


if __name__ == "__main__":
    unittest.main()
