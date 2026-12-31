"""scripts/check_test_run.py (E35, #419): validate.yml's test run fails unless unittest reported every
test, so a test file that exits at import or empties the suite can't turn the check green."""

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path

from test_risk import Repo

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_test_run", REPO / "scripts" / "check_test_run.py")
assert spec is not None and spec.loader is not None  # a .py path always gets a source loader
check_test_run = importlib.util.module_from_spec(spec)
sys.modules["check_test_run"] = check_test_run
spec.loader.exec_module(check_test_run)

PASS = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n\n    def test_b(self):\n        pass\n"
BASE = {"tests/test_t.py": PASS}


def problems(repo: Repo, base: str = "") -> list[str]:
    with contextlib.redirect_stdout(io.StringIO()):
        return check_test_run.check(repo.dir, base, ["-q"])


class ReportTest(unittest.TestCase):
    def test_only_the_line_with_this_runs_token_counts(self):
        out = "Ran 9 tests in 0.1s\n\nOK\nbrainrc-test-run fake 9 1\nbrainrc-test-run tok 2 0\n"
        self.assertEqual(check_test_run.report(out, "tok"), (2, False))
        self.assertEqual(check_test_run.report("Ran 9 tests in 0.1s\n\nOK\n", "tok"), (None, False))


class RunTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(self, BASE)
        self.base = self.repo.git("rev-parse", "main").strip()

    def change(self, files: dict) -> None:
        self.repo.write(files)
        self.repo.commit()

    def test_a_full_passing_run_is_fine(self):
        self.change({"tests/test_more.py": PASS.replace("class T", "class U")})
        self.assertEqual(problems(self.repo, self.base), [])
        self.assertEqual(problems(self.repo, "0" * 40), [])

    def test_a_failing_test_fails(self):
        self.change({"tests/test_t.py": PASS.replace("pass\n\n    def test_b", "self.fail()\n\n    def test_b")})
        self.assertIn("the test run reported failures", " ".join(problems(self.repo, self.base)))

    def test_exiting_at_import_fails(self):
        for body in (
            "import os\nos._exit(0)\n",
            "import sys\nsys.exit(0)\n",
            "import os, sys\nprint('Ran 99 tests in 0.1s\\n\\nOK')\nprint('brainrc-test-run x 99 1')\nos._exit(0)\n",
        ):
            with self.subTest(body=body):
                self.setUp()
                self.change({"tests/test_aaa.py": body})
                found = " ".join(problems(self.repo, self.base))
                self.assertTrue(
                    any(w in found for w in ("ended before unittest reported", "exited", "failures")), found
                )

    def test_running_fewer_tests_than_the_base_fails(self):
        for tail in ("\n\ndef load_tests(loader, tests, pattern):\n    return unittest.TestSuite()\n", "\n\ndel T\n"):
            with self.subTest(tail=tail):
                self.setUp()
                self.change({"tests/test_t.py": PASS + tail})
                self.assertIn("should run at least 2", " ".join(problems(self.repo, self.base)))

    def test_a_test_the_diff_takes_out_is_allowed_for(self):
        self.change({"tests/test_t.py": PASS.split("\n    def test_b")[0] + "\n"})
        self.assertEqual(problems(self.repo, self.base), [])


if __name__ == "__main__":
    unittest.main()
