"""scripts/check_pr.py: release files, one changelog fragment, and reasons on silenced checks
(#424, #428)."""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import rmtree

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "check_pr.py"
spec = importlib.util.spec_from_file_location("check_pr", SCRIPT)
assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
check_pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_pr)


def silence(*lines: str, path: str = "tests/test_x.py") -> list[str]:
    return check_pr.silence_problems(
        [(path, n, text) for n, text in enumerate(lines, 1)], {path: "\n".join(lines) + "\n"}
    )


class ReleaseFilesTest(unittest.TestCase):
    def test_one_fragment_passes(self):
        self.assertEqual(check_pr.release_problems([("A", "changelog.d/x.md"), ("M", "brainrc/cli.py")], False), [])

    def test_editing_version_changelog_or_dist_fails(self):
        files = [("M", "VERSION"), ("M", "CHANGELOG.md"), ("A", "dist/brainrc-1.0.tar.gz"), ("A", "changelog.d/x.md")]
        problems = check_pr.release_problems(files, False)
        self.assertEqual([p.split(":")[0] for p in problems], ["VERSION", "CHANGELOG.md", "dist/brainrc-1.0.tar.gz"])

    def test_no_fragment_fails_unless_labelled(self):
        self.assertIn("no-changelog", check_pr.release_problems([("M", "docs/x.md")], False)[0])
        self.assertEqual(check_pr.release_problems([("M", "docs/x.md")], True), [])

    def test_two_fragments_fail_even_with_the_label(self):
        files = [("A", "changelog.d/a.md"), ("A", "changelog.d/b.md")]
        self.assertIn("not 2", check_pr.release_problems(files, True)[0])

    def test_the_readme_and_an_edited_fragment_are_not_new_fragments(self):
        files = [("M", "changelog.d/README.md"), ("M", "changelog.d/old.md")]
        self.assertEqual(len(check_pr.release_problems(files, False)), 1)


class RiskFilesTest(unittest.TestCase):
    NEEDS = (
        ".github/workflows/risk.yml",
        ".github/workflows/new.yml",
        ".github/actions/x/action.yml",
        "scripts/risk_pr.py",
    )
    DOESNT = (
        ".github/CODEOWNERS",
        ".github/scripts/check-x.py",
        "scripts/check_pr.py",
        "brainrc/risk.py",
        "examples/.github/workflows/ci.yml",
        "scripts/risk_pr.pyc",
    )

    def test_editing_a_workflow_an_action_or_the_decision_needs_risk_high(self):
        for path in self.NEEDS:
            with self.subTest(path=path):
                problems = check_pr.risk_problems([("M", path), ("A", "changelog.d/x.md")], False)
                self.assertEqual(len(problems), 1)
                self.assertTrue(problems[0].startswith(f"{path}: "), problems)
                self.assertIn("risk:high", problems[0])
                self.assertEqual(check_pr.risk_problems([("A", path)], True), [])

    def test_other_files_dont(self):
        self.assertEqual(check_pr.risk_problems([("M", p) for p in self.DOESNT], False), [])

    def test_validate_waits_for_the_label_on_exactly_those_paths(self):
        text = (REPO / ".github/workflows/validate.yml").read_text(encoding="utf-8")
        pattern = re.compile(re.search(r"grep -qE '([^']+)'", text).group(1))
        for path in self.NEEDS + self.DOESNT:
            with self.subTest(path=path):
                self.assertEqual(bool(pattern.search(path)), check_pr.needs_risk_high(path))
        self.assertIn('flag="$flag --risk-high"', text)


class SilencedChecksTest(unittest.TestCase):
    def test_bare_markers_fail_and_ones_with_a_reason_pass(self):
        bare = silence(
            "x = f()  # noqa",
            "y = g  # noqa: E731",
            "z = h()  # type: ignore[attr-defined]",
            "if win:  # pragma: no cover",
            "v = w.x  # pyright: ignore[reportOptionalMemberAccess]",
        )
        self.assertEqual(len(bare), 5)
        self.assertEqual(
            silence(
                "x = f()  # noqa: E731  (a table of one-line handlers)",
                "z = h()  # type: ignore[attr-defined]  (set by the loader at runtime)",
                "if win:  # pragma: no cover - Windows only",
                "v = w.x  # pyright: ignore[reportOptionalMemberAccess] - typed in #486",
                "except Exception:  # noqa: BLE001: a hook that fails must fail open",
            ),
            [],
        )

    def test_a_wrapped_skip_reads_its_reason_from_the_next_lines(self):
        # #427 part 2: ruff format wraps a long skipIf over several lines.
        self.assertEqual(
            silence("@unittest.skipIf(", '    sys.platform == "win32", "Windows has no POSIX shell"', ")"), []
        )
        self.assertEqual(silence("self.skipTest(", '    "the fixture needs git"', ")"), [])
        self.assertEqual(len(silence("@unittest.skipIf(", '    sys.platform == "win32"', ")")), 1)

    def test_an_indented_skip_reads_from_its_own_column(self):
        # #501 review: the first line stays as written, so an indented skip reads from the right place.
        self.assertEqual(silence('    @unittest.skipIf(sys.platform == "win32", "no symlinks on Windows")'), [])
        self.assertEqual(silence("        self.skipTest(", '            "the fixture needs git"', "        )"), [])
        self.assertEqual(len(silence("        self.skipTest(", "            reason", "        )")), 1)

    def test_a_bracket_or_string_in_the_condition_is_not_the_reason(self):
        self.assertEqual(
            len(silence('@unittest.skipIf(x == "(",)', "def test_x(self):", '    """A body string."""')), 1
        )
        self.assertEqual(len(silence('@unittest.skipIf(name == "win32")')), 1)
        self.assertEqual(len(silence("@unittest.skipIf(x)  # no Windows here")), 1)
        self.assertEqual(silence('@unittest.skipIf(x == "(", "a bracket in the condition")'), [])
        self.assertEqual(silence('@unittest.skipUnless(x, reason="needs a network")'), [])
        self.assertEqual(silence('self.skipTest(f"needs {tool} on PATH")'), [])

    def test_an_import_after_a_path_insert_needs_no_reason(self):
        self.assertEqual(silence("import guard_gate  # noqa: E402"), [])
        self.assertEqual(len(silence("import guard_gate  # noqa: E402, F401")), 1)

    def test_skips_need_a_reason_string(self):
        bare = silence(
            "@unittest.skip",
            '@unittest.skip("")',
            "self.skipTest()",
            "raise unittest.SkipTest",
            '@unittest.skipIf(sys.platform == "win32")',
            "@unittest.skipUnless(HAVE_GIT, x)",
        )
        self.assertEqual(len(bare), 6, bare)
        self.assertEqual(
            silence(
                '@unittest.skip("needs a real Cursor install")',
                "self.skipTest('git is not on PATH')",
                'raise SkipTest("no symlinks without Developer Mode")',
                '@unittest.skipIf(sys.platform == "win32", "POSIX file modes only")',
            ),
            [],
        )

    def test_near_misses_are_not_skips(self):
        self.assertEqual(
            silence("skip = True", "self.skip_rest()", "# skip the header row", 'help="skip the network"'), []
        )

    def test_markers_inside_strings_and_docstrings_dont_count(self):
        self.assertEqual(
            silence(
                '"""Checks `# noqa` and',
                "@unittest.skip with no reason fails.",
                '"""',
                'BARE = ["x  # noqa", "@unittest.skip", f"{a} # type: ignore"]',
            ),
            [],
        )

    def test_only_python_outside_plugins_counts(self):
        self.assertEqual(silence("x  # noqa", path="docs/x.md"), [])
        self.assertEqual(silence("x  # noqa", path="plugins/brainrc/hooks/g.py"), [])
        self.assertEqual(
            silence("x  # noqa", path="overrides/claude/hooks/g.py")[0][:31], "overrides/claude/hooks/g.py:1: "
        )

    def test_a_bare_zizmor_ignore_fails_and_one_with_a_reason_passes(self):
        flow = ".github/workflows/x.yml"
        self.assertEqual(
            silence("  workflow_run: # zizmor: ignore[dangerous-triggers]", path=flow),
            [
                f"{flow}:1: `# zizmor: ignore` needs a reason on the same line, "
                "e.g. `# zizmor: ignore  (<why it can't be fixed>)`"
            ],
        )
        self.assertEqual(len(silence("        # zizmor:ignore[artipacked, template-injection]", path=flow)), 1)
        self.assertEqual(len(silence("# zizmor: ignore", path=".github/actions/a/action.yaml")), 1)
        self.assertEqual(
            len(silence("        # zizmor: ignore[E402]", path=flow)), 1
        )  # E402 is Ruff's import idiom, not a reason
        self.assertEqual(
            silence(
                "  # zizmor: ignore[dangerous-triggers] publishes after main's release, runs no PR code",
                "  workflow_run: # zizmor: ignore[dangerous-triggers] - it checks out no PR code",
                path=flow,
            ),
            [],
        )

    def test_a_zizmor_ignore_inside_a_string_or_word_isnt_one(self):
        flow = ".github/workflows/x.yml"
        self.assertEqual(
            silence(
                '        run: echo "# zizmor: ignore[artipacked]"',
                "      name: 'Skip # zizmor: ignore[x]'",
                "      url: https://example.com/a#zizmor: ignore[x]",
                path=flow,
            ),
            [],
        )
        self.assertEqual(silence("# zizmor: ignore[x]", path="plugins/brainrc/x.yml"), [])
        self.assertEqual(silence("# zizmor: ignore[x]", path="docs/x.md"), [])


class WorkflowTest(unittest.TestCase):
    def test_validate_runs_it_on_prs_and_the_gate_needs_it(self):
        text = (REPO / ".github/workflows/validate.yml").read_text()
        self.assertIn('python3 scripts/check_pr.py --base "$BASE" --head "$HEAD" $flag', text)
        self.assertIn("needs: [validate, tripwires, lint, pr-files]", text)
        self.assertIn(
            'if [ "$IS_PR" = true ]; then test "$PR_FILES" = success; else test "$PR_FILES" = skipped; fi', text
        )

    def test_the_lint_job_runs_both_workflow_tools_and_no_zizmor_config(self):
        # A zizmor.yml anywhere zizmor looks could turn an audit off without a reason on any line (#509).
        text = (REPO / ".github/workflows/validate.yml").read_text(encoding="utf-8")
        lint = text.split("\n  lint:\n", 1)[1].split("\n  pr-files:\n", 1)[0]
        self.assertIn("actionlint -shellcheck= -pyflakes=", lint)
        self.assertIn("zizmor --offline --no-config .github", lint)

    def test_the_gate_step_fails_unless_every_job_passed(self):
        # Run the gate's own script the way GitHub runs a step (bash -e). A test inside an && list
        # doesn't stop bash -e, so each must stand alone (review of #456).
        text = (REPO / ".github/workflows/validate.yml").read_text()
        step = text.split("- name: Fail unless every blocking cell", 1)[1]
        lines = step.split("run: |\n", 1)[1].splitlines()
        script = "\n".join(line[10:] for line in lines if line.startswith(" " * 10) and line.strip())
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("no bash on this machine to run the gate's script")
        ok = {"RESULT": "success", "TRIPWIRES": "success", "LINT": "success", "PR_FILES": "success", "IS_PR": "true"}
        cases = [(ok, 0), ({**ok, "IS_PR": "false", "PR_FILES": "skipped"}, 0)]
        for key in ("RESULT", "TRIPWIRES", "LINT", "PR_FILES"):
            cases += [
                ({**ok, key: "failure"}, 1),
                ({**ok, "IS_PR": "false", "PR_FILES": "skipped", key: "failure"}, 1)
                if key != "PR_FILES"
                else ({**ok, "IS_PR": "false"}, 1),
            ]
        for env, want in cases:
            with self.subTest(env=env):
                run = subprocess.run(
                    [bash, "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
                    env={"PATH": os.environ.get("PATH", ""), **env},
                    capture_output=True,
                )
                self.assertEqual(run.returncode != 0, bool(want), env)


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(rmtree, self.tmp)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "ci@example.com")
        self.git("config", "user.name", "ci")
        (self.tmp / "VERSION").write_text("1.0.0\n")
        (self.tmp / "a.py").write_text("import os\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("checkout", "-qb", "pr")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.tmp, check=True, capture_output=True)

    def run_check(self, *args):
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "--base", "main", *args], cwd=self.tmp, capture_output=True, text=True
        )
        return out.returncode, out.stdout

    def commit(self, files: dict[str, str]):
        for rel, text in files.items():
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.tmp / rel).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def test_a_clean_pr_passes(self):
        self.commit({"a.py": "import os\nimport json\n", "changelog.d/pr.md": "---\nbump: patch\n---\n- x\n"})
        self.assertEqual(self.run_check(), (0, "OK\n"))

    def test_problems_name_the_file_and_line(self):
        self.commit({"a.py": "import os\nx = 1  # noqa\n", "VERSION": "1.0.1\n"})
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("ERROR VERSION: the release workflow writes this file", out)
        self.assertIn("ERROR changelog.d: add one fragment", out)
        self.assertIn("ERROR a.py:2: `# noqa` needs a reason", out)

    def test_main_moving_on_doesnt_count_against_the_pr(self):
        self.commit({"changelog.d/pr.md": "---\nbump: patch\n---\n- x\n"})
        self.git("checkout", "-q", "main")
        self.commit({"VERSION": "1.0.1\n", "b.py": "y = 2  # noqa\n"})
        self.git("checkout", "-q", "pr")
        self.assertEqual(self.run_check(), (0, "OK\n"))


if __name__ == "__main__":
    unittest.main()
