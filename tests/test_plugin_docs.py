"""The install docs use the brainrc plugin names (AC4 to AC6). Gatework checks its own role names."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = [
    "README.md",
    "docs/install.md",
    "docs/plugins.md",
    "docs/upgrade.md",
    "docs/troubleshooting.md",
    "docs/gatework.md",
    "docs/harness-packages.md",
]
OLD = re.compile(r"ai-config@ai-config|ai-config:<|/ai-config:work|plugins/local/ai-config|\"name\": \"ai-config\"")


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def without_move_note(rel):
    """upgrade.md minus its 'From ai-config' section, which names the old plugin on purpose."""
    return re.sub(r"(?ms)^## From ai-config\n.*?(?=^#{1,2} |\Z)", "", text(rel))


class PluginDocsTest(unittest.TestCase):
    def test_install_commands_use_new_names(self):
        install = text("docs/plugins.md")
        for want in (
            "/plugin install brainrc@brainrc",
            "codex plugin add brainrc@brainrc",
            "~/.cursor/plugins/local/brainrc",
            "/gatework:brainrc-work",
            "gatework@gatework",
            "agy plugin install https://github.com/brainrc/gatework",
        ):
            self.assertIn(want, install)
        self.assertIn("/plugin install brainrc@brainrc", text("README.md"))

    def test_old_names_only_in_move_note_and_troubleshooting(self):
        for rel in DOCS:
            if rel == "docs/troubleshooting.md":
                continue
            body = without_move_note(rel) if rel == "docs/upgrade.md" else text(rel)
            self.assertIsNone(OLD.search(body), rel)

    def test_move_note(self):
        note = re.search(r"(?ms)^### Moving from ai-config\n(.*?)(?=^#{1,3} |\Z)", text("docs/upgrade.md"))
        self.assertIsNotNone(note)
        for want in (
            "/plugin uninstall ai-config@ai-config",
            "/plugin marketplace remove ai-config",
            "brainrc@brainrc",
            "brainrc:<name>",
            "doctor",
        ):
            self.assertIn(want, note.group(1))

    def test_troubleshooting_points_at_doctor_warn(self):
        t = text("docs/troubleshooting.md")
        self.assertIn("brainrc@brainrc", t)
        self.assertIn("doctor", t)
        self.assertIn("Moving from ai-config", t)
