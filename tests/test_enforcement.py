"""docs/enforcement.md lists every rule in rules/ and AGENTS.md with what enforces it (#429)."""
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TABLE = REPO / "docs" / "enforcement.md"


def plain(text: str) -> str:
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text).replace("`", "").replace("*", "").replace("\\|", "|")
    return " ".join(text.split())


def rules(repo: Path = REPO) -> list[tuple[str, str]]:
    """(file, key) per bullet: its first four words, up to any `(`, after the rules file's number:
    `00: Read the relevant code`."""
    found = []
    for path in sorted((repo / "rules").glob("*.md")) + [repo / "AGENTS.md"]:
        prefix = f"{path.name[:2]}: " if path.parent.name == "rules" else ""
        for m in re.finditer(r"^- (.+(?:\n  .+)*)", path.read_text(encoding="utf-8"), re.M):
            words = " ".join(plain(m.group(1)).split()[:4]).split("(")[0].rstrip(" :,.;")
            found.append((path.relative_to(repo).as_posix(), prefix + words))
    return found


def rows(text: str) -> list[str]:
    """The first cell of every table row but the headers."""
    cells = [re.split(r"(?<!\\)\|", line)[1] for line in text.splitlines() if line.startswith("| ")]
    return [plain(c) for c in cells if plain(c) not in ("Rule", "---")]


def problems(repo: Path = REPO) -> list[str]:
    table = rows((repo / "docs" / "enforcement.md").read_text(encoding="utf-8"))
    found, out = rules(repo), []
    for rel, key in found:
        if not any(row.startswith(key) for row in table):
            out.append(f"{rel}: no row in docs/enforcement.md starts with `{key}`")
    for row in table:
        if not any(row.startswith(key) for _, key in found):
            out.append(f"docs/enforcement.md: the row `{row}` matches no rule")
    return out


class EnforcementTableTest(unittest.TestCase):
    def test_every_rule_has_a_row_and_every_row_a_rule(self):
        self.assertEqual(problems(), [])

    def test_a_new_rule_without_a_row_fails(self):
        import shutil
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copytree(REPO / "rules", tmp / "rules")
        (tmp / "docs").mkdir()
        shutil.copy(TABLE, tmp / "docs" / "enforcement.md")
        shutil.copy(REPO / "AGENTS.md", tmp / "AGENTS.md")
        with (tmp / "rules" / "20-engineering.md").open("a") as f:
            f.write("- Name every magic number.\n")
        self.assertEqual(problems(tmp), ["rules/20-engineering.md: no row in docs/enforcement.md starts with "
                                         "`20: Name every magic number`"])


if __name__ == "__main__":
    unittest.main()
