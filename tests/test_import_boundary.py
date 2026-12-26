"""brainrc/ and the hooks stay stdlib-only, and hooks never import the brainrc package (#423).

Hooks run standalone from a harness's settings, often under a Python with nothing installed, and
`pip install brainrc` must pull in nothing. Every `import` and `from` in those files, at any depth,
names a stdlib module, the package itself (brainrc/ only) or another of brainrc's hooks (hooks only)."""

import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STDLIB = set(sys.stdlib_module_names) | {"__future__"}


def imports(path: Path) -> list[tuple[int, str]]:
    """(line, top-level module) for every absolute import in path; relative imports are skipped."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name.split(".")[0]) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            found.append((node.lineno, node.module.split(".")[0]))
    return found


def package_problems(root: Path = ROOT) -> list[str]:
    problems = []
    for path in sorted((root / "brainrc").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if "/_templates/" in f"/{rel}":  # files written into other repos, not run by brainrc
            continue
        problems += [
            f"{rel}:{line}: imports `{mod}`, which isn't in the standard library"
            for line, mod in imports(path)
            if mod not in STDLIB and mod != "brainrc"
        ]
    return problems


def hook_problems(root: Path = ROOT) -> list[str]:
    problems = []
    paths = sorted(root.glob("overrides/*/hooks/*.py"))
    hooks = {p.stem for p in paths}  # other tools' hooks put overrides/claude/hooks on sys.path
    for path in paths:
        rel = path.relative_to(root).as_posix()
        for line, mod in imports(path):
            if mod == "brainrc":
                problems.append(f"{rel}:{line}: imports `brainrc`; hooks run standalone, without it")
            elif mod not in STDLIB and mod not in hooks:
                problems.append(f"{rel}:{line}: imports `{mod}`, which isn't in the standard library")
    return problems


class ImportBoundaryTest(unittest.TestCase):
    def test_the_package_is_stdlib_only(self):
        self.assertEqual(package_problems(), [])

    def test_hooks_are_stdlib_only_and_standalone(self):
        self.assertEqual(hook_problems(), [])

    def test_a_third_party_import_or_brainrc_in_a_hook_fails_with_file_and_line(self):
        import tempfile

        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, tmp)
        (tmp / "brainrc").mkdir()
        (tmp / "brainrc/ok.py").write_text("import json\nfrom . import x\nfrom brainrc import y\n")
        (tmp / "brainrc/bad.py").write_text("import os\n\ndef f():\n    import yaml.loader\n")
        hooks = tmp / "overrides/acme/hooks"
        hooks.mkdir(parents=True)
        (hooks / "guard_common.py").write_text("import re\n")
        (hooks / "guard.py").write_text(
            "import guard_common\ntry:\n    from brainrc import risk\nexcept ImportError:\n    pass\n"
        )
        self.assertEqual(
            package_problems(tmp), ["brainrc/bad.py:4: imports `yaml`, which isn't in the standard library"]
        )
        self.assertEqual(
            hook_problems(tmp), ["overrides/acme/hooks/guard.py:3: imports `brainrc`; hooks run standalone, without it"]
        )


if __name__ == "__main__":
    unittest.main()
