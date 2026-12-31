"""docs/enforcement.md lists every rule in rules/ and AGENTS.md with what enforces it (#429), and each
row records the hash of the rule's text it was written for, so a reworded rule fails until its row is
looked at again (#459). Run this file with --hashes to print each rule's hash."""

import hashlib
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TABLE = REPO / "docs" / "enforcement.md"


def plain(text: str) -> str:
    text = re.sub(r"<!--.*?-->", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text).replace("`", "").replace("*", "").replace("\\|", "|")
    return " ".join(text.split())


def digest(text: str) -> str:
    """The short hash a row records for its rule: of the rule's whole text, as plain words."""
    return hashlib.sha256(plain(text).encode()).hexdigest()[:8]


def rules(repo: Path = REPO) -> list[tuple[str, str, str]]:
    """(file, key, hash) per bullet: its first four words, up to any `(`, after the rules file's
    number (`00: Read the relevant code`), and digest() of its text."""
    found = []
    for path in sorted((repo / "rules").glob("*.md")) + [repo / "AGENTS.md"]:
        prefix = f"{path.name[:2]}: " if path.parent.name == "rules" else ""
        for m in re.finditer(r"^- (.+(?:\n  .+)*)", path.read_text(encoding="utf-8"), re.M):
            words = " ".join(plain(m.group(1)).split()[:4]).split("(")[0].rstrip(" :,.;")
            found.append((path.relative_to(repo).as_posix(), prefix + words, digest(m.group(1))))
    return found


def rows(text: str) -> list[tuple[str, str]]:
    """(plain text, hash) of the first cell of every table row but the headers; the hash is the
    `<!-- 1a2b3c4d -->` comment that ends the cell, or ""."""
    cells = [re.split(r"(?<!\\)\|", line)[1] for line in text.splitlines() if line.startswith("| ")]
    return [
        (plain(c), m[1] if (m := re.search(r"<!-- ([0-9a-f]{8}) -->", c)) else "")
        for c in cells
        if plain(c) not in ("Rule", "---")
    ]


def problems(repo: Path = REPO) -> list[str]:
    table = rows((repo / "docs" / "enforcement.md").read_text(encoding="utf-8"))
    found, out = rules(repo), []
    for rel, key, h in found:
        matches = [row_hash for row, row_hash in table if row.startswith(key)]
        if not matches:
            out.append(f"{rel}: no row in docs/enforcement.md starts with `{key}`")
        elif not any(matches):
            out.append(
                f"{rel}: the row for `{key}` has no rule hash yet; check the row fits the rule, then "
                f"end its first cell with `<!-- {h} -->`"
            )
        elif h not in matches:
            out.append(
                f"{rel}: the rule `{key}` changed since its row was written; check the row still "
                f"fits, then end its first cell with `<!-- {h} -->`"
            )
    for row, _ in table:
        if not any(row.startswith(key) for _, key, _ in found):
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
        self.assertEqual(
            problems(tmp),
            ["rules/20-engineering.md: no row in docs/enforcement.md starts with `20: Name every magic number`"],
        )

    def test_a_rule_reworded_after_its_first_words_fails(self):
        # #459: the first four words still match, but the rule's meaning moved
        import shutil
        import tempfile

        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copytree(REPO / "rules", tmp / "rules")
        (tmp / "docs").mkdir()
        shutil.copy(TABLE, tmp / "docs" / "enforcement.md")
        shutil.copy(REPO / "AGENTS.md", tmp / "AGENTS.md")
        path = tmp / "rules" / "00-core.md"
        text = path.read_text(encoding="utf-8")
        old = next(line for line in text.splitlines() if line.startswith("- Read the relevant code"))
        path.write_text(text.replace(old, old.rstrip(".") + ", or skip it when in a hurry."), encoding="utf-8")
        [problem] = problems(tmp)
        self.assertTrue(problem.startswith("rules/00-core.md: the rule `00: Read the relevant code` changed"), problem)

    def test_a_row_without_a_hash_says_so(self):
        import shutil
        import tempfile

        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copytree(REPO / "rules", tmp / "rules")
        shutil.copy(REPO / "AGENTS.md", tmp / "AGENTS.md")
        (tmp / "docs").mkdir()
        table = TABLE.read_text(encoding="utf-8")
        row = next(line for line in table.splitlines() if line.startswith("| 00: Read the relevant code"))
        (tmp / "docs" / "enforcement.md").write_text(
            table.replace(row, re.sub(r" <!-- [0-9a-f]{8} -->", "", row)), encoding="utf-8"
        )
        [problem] = problems(tmp)
        self.assertTrue(
            problem.startswith("rules/00-core.md: the row for `00: Read the relevant code` has no rule hash yet"),
            problem,
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["--hashes"]:
        for rel, key, h in rules():
            print(f"{h}  {rel}: {key}")
    else:
        unittest.main()
