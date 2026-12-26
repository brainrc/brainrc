"""Run the unittest suite and check that it reported every test (E35, #419).

A test file can end the run before unittest reports (`os._exit(0)` at import) or shrink it (an empty
`load_tests`, `del SomeTest`), and the run still exits 0: auto-merge would then wait on a green
`validate` that ran nothing. So validate.yml runs the tests through this script, which passes the
arguments on to `python3 -m unittest discover -s tests`, prints the run as it goes, then fails unless:
- the run exited 0, and unittest itself reported N tests run, all passed;
- with --base, N is at least the base commit's test count less the test definitions the diff takes
  out (`brainrc risk` grades those medium, so a person sees them). The base count loads the base
  commit's suite on this same runner, so platform-only tests count the same on both sides.
An empty or all-zero --base (the first push of a branch) checks the report only.
The report is a line the run prints after unittest returns, with a random token that this script
sends on stdin and the run reads before it imports any test: a test that prints `Ran 999 tests` and
`OK`, then exits, doesn't make one. Test code can still dig the token out of the running process
(its frames or memory); `brainrc risk` grades a diff that reaches for them, exits, patches the runner
or changes a result medium, so a person reads it.
"""

from __future__ import annotations

import argparse
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from brainrc.risk import removed_tests  # noqa: E402

COUNT = "import unittest; print(unittest.defaultTestLoader.discover('tests').countTestCases())"
# Reads the token, points stdin at the null device (tests and the commands they start get no pipe),
# runs the suite like `python3 -m unittest discover -s tests ARGS` and prints the report line.
RUNNER = """
def _run():
    import os, sys, unittest
    token = sys.stdin.readline().strip()
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    sys.stdin = open(os.devnull)
    result = unittest.main(module=None, argv=["python -m unittest", "discover", "-s", "tests", *sys.argv[1:]],
                           exit=False).result
    sys.stderr.flush()
    print("brainrc-test-run", token, result.testsRun, int(result.wasSuccessful()), flush=True)
    return 0 if result.wasSuccessful() else 1
raise SystemExit(_run())
"""
REPORT = re.compile(r"(?m)^brainrc-test-run (\S+) (\d+) ([01])$")


def report(output: str, token: str) -> tuple[int | None, bool]:
    """(tests run, whether all passed) from the run's own report line, or (None, False) without one."""
    found = [m for m in REPORT.finditer(output) if m.group(1) == token]
    return (int(found[-1].group(2)), found[-1].group(3) == "1") if found else (None, False)


def run(args: list[str], cwd: Path) -> tuple[int, str, str]:
    """Run the suite, echoing its output, and return (exit code, output, token)."""
    token = secrets.token_hex(16)
    proc = subprocess.Popen(
        [sys.executable, "-c", RUNNER, *args],
        cwd=cwd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    proc.stdin.write(token + "\n")  # pyright: ignore[reportOptionalMemberAccess] - typed in #486
    proc.stdin.close()  # pyright: ignore[reportOptionalMemberAccess] - typed in #486
    out = []
    with proc.stdout:  # pyright: ignore[reportOptionalContextManager] - typed in #486
        for line in proc.stdout:  # pyright: ignore[reportOptionalIterable] - typed in #486
            sys.stdout.write(line)
            out.append(line)
    sys.stdout.flush()
    return proc.wait(), "".join(out), token


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, errors="replace").stdout


def floor(cwd: Path, base: str) -> tuple[int, int, int]:
    """(the base commit's test count, test definitions the diff takes out, the count to reach)."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "base"
        git(cwd, "worktree", "add", "--detach", str(tree), base)
        try:
            count = int(
                subprocess.run(
                    [sys.executable, "-c", COUNT], cwd=tree, check=True, capture_output=True, text=True
                ).stdout.split()[-1]
            )
        finally:
            git(cwd, "worktree", "remove", "--force", str(tree))
    removed = removed_tests(git(cwd, "diff", "-U0", "-M", "--no-color", "--no-ext-diff", base, "HEAD"))
    return count, removed, count - removed


def check(cwd: Path, base: str, args: list[str]) -> list[str]:
    """Run the suite in cwd; the problems with its report, empty when it's complete."""
    if base.strip("0"):
        try:
            git(cwd, "cat-file", "-e", f"{base}^{{commit}}")
        except subprocess.CalledProcessError:
            print(f"::warning::base {base} isn't in this checkout; checking the run's report only.")
            base = ""
    else:
        base = ""
    want = floor(cwd, base) if base else None
    code, output, token = run(args, cwd)
    ran, ok = report(output, token)
    problems = []
    if code:
        problems.append(f"the test run exited {code}")
    if ran is None:
        problems.append("the test run ended before unittest reported: a test or an import stopped it")
    elif not ok:
        problems.append("the test run reported failures")
    if want and ran is not None and ran < want[2]:
        problems.append(
            f"the run ran {ran} tests; the base commit has {want[0]} and the diff takes out "
            f"{want[1]} test definition(s), so it should run at least {want[2]}"
        )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--base", default="", help="the commit to compare the test count with")
    known, rest = parser.parse_known_args(argv)
    problems = check(Path.cwd(), known.base, [a for a in rest if a != "--"])
    for problem in problems:
        print(f"::error::{problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
