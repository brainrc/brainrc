"""Every text file brainrc, its scripts and its hooks open names an encoding (#506).

Ruff's PLW1514 only flags a call on something it can tell is a path or a file; this walks the
syntax tree, so `owned_file().write_text(text)` fails here too. Windows reads and writes cp1252
by default, so a call without an encoding breaks there on any non-ASCII text."""

import ast
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROOTS = ("brainrc", "scripts", "overrides")
# Modules whose `.open` isn't a text file: os.open takes flags, the rest are binary or not files.
NOT_FILES = {"os", "io", "gzip", "tarfile", "zipfile", "webbrowser", "codecs", "tokenize", "subprocess"}


def _mode(call: ast.Call, position: int) -> str | None:
    """The call's mode when it's a plain string, "" when it can't be read, None when it's left out."""
    node = next((k.value for k in call.keywords if k.arg == "mode"), None)
    if node is None and len(call.args) > position:
        node = call.args[position]
    if node is None:
        return None
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def missing(source: str) -> list[int]:
    """Lines of text-mode open(), Path.open(), read_text() and write_text() calls with no encoding."""
    found = []
    for call in ast.walk(ast.parse(source)):
        if not isinstance(call, ast.Call) or any(k.arg in ("encoding", None) for k in call.keywords):
            continue
        f, mode = call.func, None
        if isinstance(f, ast.Attribute) and f.attr in ("read_text", "write_text"):
            found.append(call.lineno)
            continue
        if isinstance(f, ast.Attribute) and f.attr == "open":
            if isinstance(f.value, ast.Name) and f.value.id in NOT_FILES:
                continue
            mode = _mode(call, 0)
        elif isinstance(f, ast.Name) and f.id == "open":
            mode = _mode(call, 1)
        else:
            continue
        if mode is None or (mode and "b" not in mode):
            found.append(call.lineno)
    return found


class EncodingTest(unittest.TestCase):
    def test_every_text_file_opened_names_an_encoding(self):
        bad = [
            f"{path.relative_to(REPO).as_posix()}:{line}"
            for root in ROOTS
            for path in sorted((REPO / root).rglob("*.py"))
            for line in missing(path.read_text(encoding="utf-8"))
        ]
        self.assertEqual(bad, [], 'add encoding="utf-8" (AGENTS.md)')

    def test_it_finds_what_ruff_cant_type(self):
        self.assertEqual(
            missing(
                "owned().write_text(t)\n"
                "p.read_text()\n"
                "open(p)\n"
                "open(p, 'a')\n"
                "p.open(mode='w')\n"
                "x.read_text(encoding='utf-8')\n"
                "open(p, 'rb')\n"
                "p.open('wb')\n"
                "os.open(p, os.O_RDONLY)\n"
                "open(p, **kw)\n"
            ),
            [1, 2, 3, 4, 5],
        )


if __name__ == "__main__":
    unittest.main()
